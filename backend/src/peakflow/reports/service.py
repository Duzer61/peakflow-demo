"""Принятие PDF и чтение карточек с атомарным permit/job/outbox."""

import json
from collections.abc import Callable
from datetime import datetime
from math import ceil
from shutil import disk_usage
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Engine, RowMapping, text
from sqlalchemy.orm import Session

from peakflow.auth.access import Access, locked_access, read_access
from peakflow.calculations.calendar import local_today, resolve_detail
from peakflow.config import (
    POSTGRES_LOCK_TIMEOUT_MS,
    POSTGRES_STATEMENT_TIMEOUT_MS,
    STAGE_MIN_FREE_BYTES,
    load_settings,
)
from peakflow.contract.reports import ReportParameters, ReportRequest
from peakflow.db.queries import SERVICE_CONTROL_ID, Queries
from peakflow.errors import Rejected
from peakflow.measurements.comments import normalize_comment
from peakflow.operations.models import ReceiptDetails
from peakflow.operations.repository import OperationRepository
from peakflow.operations.service import Operations
from peakflow.reports.limits import (
    ACTIVE_REPORT_STATES,
    REPORT_CAPACITY_RETRY_SECONDS,
    REPORT_CARD_TTL,
    REPORT_COMMENT_CODEPOINTS_MAX,
    REPORT_FIRST_START_TTL,
    REPORT_JOB_TTL,
    REPORT_QUEUE_CAPACITY,
    REPORT_QUOTA_RETENTION,
    REPORT_QUOTA_WINDOWS,
)
from peakflow.reports.repository import finish
from peakflow.security.primitives import canonical, mac


def status(row: RowMapping, now: datetime) -> dict[str, Any]:
    """Срок доступа действует независимо от запуска физической очистки."""
    state = row["state"]
    code = row["error_code"]
    if state in ACTIVE_REPORT_STATES and (
        now >= row["deadline_at"] or (row["attempt"] == 0 and now >= row["first_start_until"])
    ):
        state, code = "failed", "report_timeout"
    if state == "ready" and now >= row["access_until"]:
        state = "expired"
    return {
        "id": str(row["id"]),
        "state": state,
        "accepted_at": row["accepted_at"].isoformat(),
        "ready_at": row["ready_at"].isoformat() if row["ready_at"] else None,
        "ready_utc_offset_seconds": row.get("ready_utc_offset_seconds"),
        "available_until": row["access_until"].isoformat() if row["access_until"] else None,
        "error_code": code,
        "comment_codepoints": row.get("comment_codepoints"),
        "downloaded": state == "ready" and bool(row.get("downloaded")),
    }


def owned(q: Queries, owner: UUID, identity: str | None, now: datetime) -> RowMapping:
    """Выбрать только собственную ещё видимую карточку, без раскрытия чужого ID."""
    row = q.one(
        "SELECT * FROM report_jobs WHERE account_id=:owner "
        "AND (terminal_at IS NULL OR terminal_at>:cutoff) "
        + ("AND id=:id " if identity else "")
        + "ORDER BY accepted_at DESC,id DESC LIMIT 1",
        owner=owner,
        id=identity,
        cutoff=now - REPORT_CARD_TTL,
    )
    if row is None:
        raise Rejected("resource_not_found")
    return row


def acknowledge(q: Queries, owner: UUID, identity: str | None, now: datetime) -> dict[str, Any]:
    """Идемпотентно отметить доступный ready под account lock, без продления срока."""
    if identity is None:
        raise Rejected("resource_not_found")
    row = owned(q, owner, identity, now)
    if row["state"] == "expired" or (row["state"] == "ready" and row["access_until"] <= now):
        raise Rejected("report_expired")
    if row["state"] != "ready":
        raise Rejected("resource_not_found")
    if not row["downloaded"]:
        updated = q.one(
            "UPDATE report_jobs SET downloaded=true WHERE id=:id AND account_id=:owner "
            "AND state='ready' AND access_until>:now RETURNING *",
            id=row["id"],
            owner=owner,
            now=now,
        )
        if updated is None:
            raise Rejected("report_expired")
        row = updated
    return status(row, now)


def validate_content(q: Queries, owner: UUID, params: ReportParameters) -> None:
    """Проверить пустоту и нормализованный бюджет без фиксации снимка/изменения дневника."""
    # Эти owner-scoped поля прочитаны внутри RR либо под account lock,
    # который сериализует все изменения дневника, включая исторические записи.
    rows = q.rows(
        "SELECT comment FROM measurements WHERE account_id=:owner "
        "AND measured_on BETWEEN :start AND :end",
        owner=owner,
        start=params.range.start,
        end=params.range.end,
    )
    if not rows:
        raise Rejected("report_empty")
    total = (
        sum(len(normalize_comment(row["comment"])) for row in rows)
        if params.include_comments
        else 0
    )
    if total > REPORT_COMMENT_CODEPOINTS_MAX:
        raise Rejected("report_comments_limit", comment_codepoints=total)


def check_quota(q: Queries, owner: UUID, now: datetime) -> None:
    """
    Проверить оба скользящих окна под account lock; replay сюда не попадает.

    При отзыве права записей может быть больше лимита. Нужна дата выхода всех
    лишних записей, а не просто самая ранняя; обе квоты должны освободиться.
    """
    rows = q.rows(
        "SELECT accepted_at FROM report_requests WHERE account_id=:owner "
        "AND accepted_at>:since ORDER BY accepted_at DESC",
        owner=owner,
        since=now - REPORT_QUOTA_RETENTION,
    )
    waits = []
    for window, limit in REPORT_QUOTA_WINDOWS:
        times = [r["accepted_at"] for r in rows if r["accepted_at"] > now - window]
        if len(times) >= limit:
            waits.append(ceil((times[limit - 1] + window - now).total_seconds()))
    if waits:
        raise Rejected("report_rate_limited", max(waits))


class ReportService:
    """Короткие транзакции запросов PDF; renderer/сеть здесь не запускаются."""

    def __init__(self, engine: Engine, *, clock: Callable[[], datetime] | None = None) -> None:
        """Сохранить зависимости без SQL и состояния конкретного браузера."""
        self.engine, self.clock = engine, clock

    def handle(
        self,
        action: str,
        data: dict[str, Any],
        target: str | None,
        cookies: dict[str, str],
        csrf: str,
        origin: str | None,
        ip: str,
        now: datetime,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        """Выбрать транзакционный сценарий PDF и вернуть ответ без изменения cookie."""
        now = self.clock() if self.clock else now
        if action in {"reportCreate", "reportDownloaded"} and origin != load_settings().origin:
            raise Rejected("origin_rejected")
        if action == "reportCreate":
            return self._create(data, cookies, csrf, now), {}
        if action == "reportDownloaded":
            return self._mark_downloaded(target, cookies, csrf, now), {}
        return self._read_status(action, target, cookies, csrf, now), {}

    def _mark_downloaded(
        self, target: str | None, cookies: dict[str, str], csrf: str, now: datetime
    ) -> dict[str, Any]:
        """Подтвердить скачивание владельцем под блокировкой и со свежим временем."""
        with Session(self.engine) as session, session.begin():
            session.execute(text(f"SET LOCAL lock_timeout='{POSTGRES_LOCK_TIMEOUT_MS}ms'"))
            session.execute(
                text(f"SET LOCAL statement_timeout='{POSTGRES_STATEMENT_TIMEOUT_MS}ms'")
            )
            q = Queries(session)
            access = locked_access(q, cookies, csrf, now, self.clock)
            return acknowledge(q, access.account_id, target, access.now)

    def _read_status(
        self, action: str, target: str | None, cookies: dict[str, str], csrf: str, now: datetime
    ) -> dict[str, Any]:
        """Прочитать карточку владельца, для текущего статуса приложить доступные PDF."""
        with Session(self.engine) as session, session.begin():
            q = Queries(session)
            access = read_access(q, cookies, csrf, now, False)
            result = status(owned(q, access.account_id, target, now), now)
            if action == "reportCurrent":
                result["available"] = [
                    status(r, now)
                    for r in q.rows(
                        "SELECT * FROM report_jobs WHERE account_id=:owner AND state='ready' "
                        "AND access_until>:now ORDER BY ready_at DESC,id DESC",
                        owner=access.account_id,
                        now=now,
                    )
                ]
            return result

    def _create(
        self, data: dict[str, Any], cookies: dict[str, str], csrf: str, now: datetime
    ) -> dict[str, Any]:
        """
        Допустить запрос под service/account locks и переиспользовать либо создать job.

        Новое задание, квота, outbox, receipt и обновление idle имеют общий commit.
        Replay возвращает карточку до новых проверок диапазона и расхода квоты.
        """
        params = ReportParameters.model_validate(
            ReportRequest.model_validate(data).model_dump(exclude={"operation"})
        )
        with Session(self.engine) as session, session.begin():
            session.execute(text(f"SET LOCAL lock_timeout='{POSTGRES_LOCK_TIMEOUT_MS}ms'"))
            session.execute(
                text(f"SET LOCAL statement_timeout='{POSTGRES_STATEMENT_TIMEOUT_MS}ms'")
            )
            q = Queries(session)
            q.one(f"SELECT id FROM service_control WHERE id={SERVICE_CONTROL_ID} FOR UPDATE")
            access = locked_access(q, cookies, csrf, now, self.clock)
            now = access.now
            ops = Operations(OperationRepository(session))
            permit, receipt = ops.admit(access.operations(), data, "report_create", None)
            if permit.account_id != str(access.account_id):
                raise Rejected("authentication_required")
            if receipt:
                return status(owned(q, access.account_id, str(receipt["resource_id"]), now), now)
            if params.range.end > local_today(now, params.range.timezone):
                raise Rejected("range_invalid")
            days = (params.range.end - params.range.start).days + 1
            try:
                detail = resolve_detail(days, params.detail)
            except ValueError:
                raise Rejected("range_invalid") from None
            payload = params.model_dump(mode="json")
            request_digest = mac("report-request", canonical(payload))
            payload["detail"] = detail
            identity = _reusable_job(q, access.account_id, now, request_digest)
            if identity is None:
                identity = _enqueue_report(q, access, params, payload, request_digest)
            ops.receipt(access.operations(), permit, ReceiptDetails(identity, None, None, None))
            q.execute(
                "UPDATE sessions SET last_activity_at=:now WHERE id=:id",
                now=now,
                id=access.session_id,
            )
            return status(owned(q, access.account_id, str(identity), now), now)


def _reusable_job(q: Queries, owner: UUID, now: datetime, request_digest: bytes) -> UUID | None:
    """
    Под service/account locks проверить совпадение активного запроса.

    Истёкшее queued-задание завершить в транзакции вызывающего, сохранив
    физический слот рендера. Для несовпадающего активного запроса вернуть отказ.
    """
    active = q.one(
        "SELECT * FROM report_jobs WHERE account_id=:owner AND state = ANY(:states)",
        owner=owner,
        states=list(ACTIVE_REPORT_STATES),
    )
    if (
        active
        and active["state"] == "queued"
        and (
            now >= active["deadline_at"]
            or (active["attempt"] == 0 and now >= active["first_start_until"])
        )
    ):
        # Очередь ещё не выполняет физический I/O. Срок действует и без
        # maintenance; renderer slot здесь никогда не освобождается.
        finish(q, active["id"], now, "report_timeout")
        active = None
    if active:
        if bytes(active["request_digest"]) != request_digest:
            raise Rejected("report_active")
        identity: UUID = active["id"]
        return identity
    return None


def _enqueue_report(
    q: Queries,
    access: Access,
    params: ReportParameters,
    payload: dict[str, Any],
    request_digest: bytes,
) -> UUID:
    """Проверить содержимое, ёмкость и квоты, затем записать job и outbox без commit."""
    now = access.now
    settings = load_settings()
    # Проверка касается новых jobs. Replay и чтение готового PDF доступны при низком месте.
    if settings.deployed and disk_usage(settings.report_directory).free < STAGE_MIN_FREE_BYTES:
        raise Rejected("report_capacity", REPORT_CAPACITY_RETRY_SECONDS)
    validate_content(q, access.account_id, params)
    if (
        q.rows(
            "SELECT count(*) AS n FROM report_jobs WHERE state = ANY(:states)",
            states=list(ACTIVE_REPORT_STATES),
        )[0]["n"]
        >= REPORT_QUEUE_CAPACITY
    ):
        raise Rejected("report_capacity", REPORT_CAPACITY_RETRY_SECONDS)
    if not access.report_quota_exempt:
        check_quota(q, access.account_id, now)
    identity = uuid4()
    q.execute(
        "INSERT INTO report_jobs(id,account_id,request_digest,parameters,accepted_at,"
        "first_start_until,deadline_at) VALUES(:id,:owner,:digest,"
        "CAST(:payload AS jsonb),"
        ":now,:first,:deadline)",
        id=identity,
        owner=access.account_id,
        digest=request_digest,
        payload=json.dumps(payload),
        now=now,
        first=now + REPORT_FIRST_START_TTL,
        deadline=now + REPORT_JOB_TTL,
    )
    q.execute(
        "INSERT INTO report_requests(id,account_id,accepted_at) VALUES(:id,:owner,:now)",
        id=uuid4(),
        owner=access.account_id,
        now=now,
    )
    q.execute(
        "INSERT INTO outbox(id,report_id,available_at) VALUES(:id,:job,:now)",
        id=uuid4(),
        job=identity,
        now=now,
    )
    return identity
