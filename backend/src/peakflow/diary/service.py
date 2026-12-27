"""Транзакционная граница дневника и подтверждённого изменения параметров."""

import hmac
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from peakflow.activity.service import Event, MeasurementActivityKind, record
from peakflow.auth.access import Access, locked_access, read_access
from peakflow.calculations.calendar import local_today
from peakflow.config import POSTGRES_LOCK_TIMEOUT_MS, POSTGRES_STATEMENT_TIMEOUT_MS, load_settings
from peakflow.contract import models as m
from peakflow.db.queries import Queries
from peakflow.diary.comparison import confirmation, resolve
from peakflow.diary.queries import read
from peakflow.diary.repository import DiaryRepository
from peakflow.diary.snapshot import load
from peakflow.errors import Rejected
from peakflow.measurements.comments import normalize_comment
from peakflow.operations.models import OperationKind, ReceiptDetails
from peakflow.operations.repository import OperationRepository
from peakflow.operations.service import Operations

ACTIVITY_KINDS: dict[str, MeasurementActivityKind] = {
    "measurementCreate": "measurement_create",
    "measurementUpdate": "measurement_update",
    "measurementDelete": "measurement_delete",
}
KINDS: dict[str, OperationKind] = {**ACTIVITY_KINDS, "comparisonApply": "comparison_update"}
ACTIONS = {*KINDS, "measurement", "comparison", "comparisonPreview", "today", "overview", "history"}


def handle(
    engine: Engine,
    clock: Callable[[], datetime] | None,
    action: str,
    data: dict[str, Any],
    target: str | None,
    cookies: dict[str, str],
    csrf: str,
    origin: str | None,
    now: datetime,
) -> dict[str, Any]:
    """
    Выполнить один сценарий; эффект, ревизии и receipt имеют общий commit.

    Чтения используют read-only REPEATABLE READ без блокирующей Context.
    Запись сериализует browser→account→measurement через Context; свежие часы
    после locks защищают permit/session от истечения во время ожидания.
    После подтверждённого commit запись активности имеет отдельную транзакцию.
    Неизвестный commit и статистика при replay не повторяются автоматически.
    """
    post = action not in {"measurement", "comparison"}
    if post and origin != load_settings().origin:
        raise Rejected("origin_rejected")
    now = clock() if clock else now
    if action not in KINDS:
        with Session(engine) as session, session.begin():
            session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
            session.execute(
                text(f"SET LOCAL statement_timeout='{POSTGRES_STATEMENT_TIMEOUT_MS}ms'")
            )
            account = read_access(Queries(session), cookies, csrf, now, post)
            repo = DiaryRepository(session, account.account_id)
            if action == "comparisonPreview":
                proposed = m.ComparisonPreviewRequest.model_validate(data)
                if proposed.expected_revision != account.comparison_revision:
                    raise Rejected("comparison_revision_conflict")
                today = local_today(now, proposed.timezone)
                old_settings, _ = repo.settings()
                previous = resolve(old_settings, today)
                candidate = resolve(proposed.settings, today)
                return {
                    "expected_revision": proposed.expected_revision,
                    "confirmation": confirmation(
                        account.browser_id,
                        account.account_id,
                        account.security_revision,
                        proposed,
                        previous,
                        candidate,
                    ),
                    "previous": asdict(previous.value),
                    "proposed": asdict(candidate.value),
                }
            snapshot = load(repo, action, data, target, now)
        # Все SQL-чтения закончены: расчёты и сериализация не удерживают RR-транзакцию.
        return read(action, data, target, account, snapshot, now)
    activity = None
    undo = None
    with Session(engine) as session, session.begin():
        session.execute(text(f"SET LOCAL lock_timeout='{POSTGRES_LOCK_TIMEOUT_MS}ms'"))
        session.execute(text(f"SET LOCAL statement_timeout='{POSTGRES_STATEMENT_TIMEOUT_MS}ms'"))
        queries = Queries(session)
        ctx = locked_access(queries, cookies, csrf, now, clock)
        operations = Operations(OperationRepository(session))
        permit, receipt = operations.admit(ctx.operations(), data, KINDS[action], target)
        if receipt:
            return operations.result(ctx.operations(), permit.operation_id)
        # Анонимный permit не может быть перенесён на позднее вошедший аккаунт.
        if permit.account_id != str(ctx.account_id):
            raise Rejected("authentication_required")
        repo = DiaryRepository(session, ctx.account_id)
        if action == "comparisonApply":
            revision = update_comparison(data, ctx, repo)
            resource: UUID = ctx.account_id
        else:
            if action == "measurementCreate" and data.get("undo_deletion_id") is not None:
                undo = UUID(str(data["undo_deletion_id"]))
                removed_at = operations.repo.claim_deletion(ctx.operations(), undo)
                if removed_at is None:
                    raise Rejected("operation_unknown")
                activity = Event(ctx.account_id, "measurement_delete", undo, removed_at)
            else:
                activity = Event(
                    ctx.account_id, ACTIVITY_KINDS[action], UUID(permit.operation_id), ctx.now
                )
            resource, revision = update_measurement(action, data, target, ctx, repo)
        # Новое явное действие пользователя обновляет idle вместе с эффектом.
        # Replay вернулся выше: потерянный ответ не создаёт второе посещение.
        queries.execute(
            "UPDATE sessions SET last_activity_at=:now WHERE id=:id",
            now=ctx.now,
            id=ctx.session_id,
        )
        # Ревизии принадлежат предметному эффекту; operations не выбирает их по kind.
        row = queries.one(
            "SELECT measurements_revision,comparison_revision FROM accounts WHERE id=:id",
            id=ctx.account_id,
        )
        assert row is not None
        result = operations.receipt(
            ctx.operations(),
            permit,
            ReceiptDetails(
                resource, revision, row["measurements_revision"], row["comparison_revision"]
            ),
        )
    if activity is not None:
        record(engine, activity, cancelled=undo is not None)
    return result


def update_comparison(data: dict[str, Any], ctx: Access, repo: DiaryRepository) -> int:
    """Применить ровно показанный вариант под account lock без нового таймера."""
    request = m.ComparisonApply.model_validate(data)
    if request.expected_revision != ctx.comparison_revision:
        raise Rejected("comparison_revision_conflict")
    today = local_today(ctx.now, request.timezone)
    old_settings, _ = repo.settings()
    previous = resolve(old_settings, today)
    proposed = resolve(request.settings, today)
    expected = confirmation(
        ctx.browser_id,
        ctx.account_id,
        ctx.security_revision,
        request,
        previous,
        proposed,
    )
    if not hmac.compare_digest(expected, request.confirmation):
        raise Rejected("comparison_confirmation_changed")
    if old_settings == request.settings:
        return request.expected_revision
    repo.save_settings(request.settings, today)
    Queries(repo.session).execute(
        "UPDATE accounts SET comparison_revision=comparison_revision+1 WHERE id=:id",
        id=ctx.account_id,
    )
    return request.expected_revision + 1


def update_measurement(
    action: str, data: dict[str, Any], target: str | None, ctx: Access, repo: DiaryRepository
) -> tuple[UUID, int]:
    """Проверить CAS/слот/местное сегодня и изменить исходник в текущей транзакции."""
    creating = action == "measurementCreate"
    old = repo.measurement(target or str(UUID(int=0))) if not creating else None
    if not creating:
        if old is None:
            raise Rejected("resource_not_found")
        if old.revision != data["expected_revision"]:
            raise Rejected("measurement_revision_conflict")
    identity = uuid4() if creating else UUID(target or "")
    revision = 1 if creating else old.revision + 1 if old else 1
    if action == "measurementDelete":
        repo.delete(str(identity))
    else:
        value = m.MeasurementInput.model_validate(data["measurement"])
        if value.date > local_today(ctx.now, value.timezone):
            raise Rejected("measurement_future")
        if repo.slot(value, str(identity) if not creating else None):
            raise Rejected("measurement_slot_occupied")
        # Receipt относится к исходному payload: его digest не меняется
        # при обновлении правил форматирования/повторе старого запроса.
        # Нормализуем только сохраняемую проекцию после проверки лимита DTO.
        value = value.model_copy(update={"comment": normalize_comment(value.comment)})
        repo.save(identity, value, revision, creating)
    Queries(repo.session).execute(
        "UPDATE accounts SET measurements_revision=measurements_revision+1 WHERE id=:id",
        id=ctx.account_id,
    )
    return identity, revision


class DiaryService:
    """Предметная точка входа дневника/измерений/сравнения одного приложения."""

    def __init__(self, engine: Engine, *, clock: Callable[[], datetime] | None = None) -> None:
        """Сохранить engine/часы без SQL и состояния конкретного браузера."""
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
        """Выполнить существующий сценарий; дневник не выпускает cookie."""
        return handle(self.engine, self.clock, action, data, target, cookies, csrf, origin, now), {}
