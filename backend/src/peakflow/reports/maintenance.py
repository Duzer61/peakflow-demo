"""Доставка только ID и безопасная сверка файлов/сроков с PostgreSQL."""

from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID

from sqlalchemy import Engine, RowMapping
from sqlalchemy.orm import Session

from peakflow.accounts.deletion import purge
from peakflow.db.queries import SERVICE_CONTROL_ID, Queries
from peakflow.reports.events import emit
from peakflow.reports.limits import (
    ACTIVE_REPORT_STATES,
    RENDERING_REPORT_STATES,
    REPORT_HEARTBEAT_STALE,
    REPORT_QUOTA_RETENTION,
)
from peakflow.reports.repository import cancel, finish, locked_control, recover_renderer
from peakflow.reports.storage import PART_SUFFIX, PDF_SUFFIX, Storage

# Lease защищает захват до публикации. Повторная доставка восстанавливает
# поручение при потере брокером сообщения.
OUTBOX_LEASE = timedelta(seconds=30)
OUTBOX_REPUBLISH_DELAY = timedelta(seconds=30)
# За один проход диспетчер берёт ограниченную пачку PDF.
OUTBOX_BATCH_SIZE = 10


def dispatch(engine: Engine, publish: Callable[[str], None], now: datetime) -> None:
    """Lease фиксируется до сети; publish-before-mark допускает безопасный дубликат."""
    with Session(engine) as s, s.begin():
        q = Queries(s)
        rows = q.rows(
            "SELECT o.id,o.report_id FROM outbox o JOIN report_jobs j ON j.id=o.report_id "
            "WHERE j.state='queued' AND j.deadline_at>:now "
            "AND (j.next_attempt_at IS NULL OR j.next_attempt_at<=:now) "
            "AND o.available_at<=:now AND (o.leased_until IS NULL OR o.leased_until<=:now) "
            "ORDER BY o.available_at LIMIT :batch_size FOR UPDATE OF o SKIP LOCKED",
            now=now,
            batch_size=OUTBOX_BATCH_SIZE,
        )
        for row in rows:
            q.execute(
                "UPDATE outbox SET leased_until=:lease,attempts=attempts+1 WHERE id=:id",
                id=row["id"],
                lease=now + OUTBOX_LEASE,
            )
    for row in rows:
        publish(str(row["report_id"]))
        emit("report_delivery_published")
        with Session(engine) as s, s.begin():
            # Повторная адресная доставка восстанавливает намерение после потери
            # Redis; число попыток job задаётся только worker в PostgreSQL.
            Queries(s).execute(
                "UPDATE outbox SET published_at=:now,available_at=:next WHERE id=:id",
                id=row["id"],
                now=now,
                next=now + OUTBOX_REPUBLISH_DELAY,
            )


def _reconcile(
    q: Queries, storage: Storage, now: datetime, control: RowMapping, *, renderer_stopped: bool
) -> None:
    """
    Сверить задания, файлы и передачи под одним service lock.

    renderer_stopped означает владение flock на весь проход. Устаревший
    heartbeat меняет только состояние надзора; активное задание сохраняется.
    """
    if (
        not renderer_stopped
        and control["heartbeat_at"]
        and control["heartbeat_at"] <= now - REPORT_HEARTBEAT_STALE
    ):
        q.execute(
            "UPDATE service_control SET renderer_state='suspect' "
            f"WHERE id={SERVICE_CONTROL_ID} AND renderer_state='running'"
        )
    active: UUID | None = None if renderer_stopped else control["renderer_id"]
    _close_inactive_jobs(q, now, active)
    _remove_files(q, storage, now, active, renderer_stopped=renderer_stopped)
    _expire_report_data(q, now, active)
    _confirm_transfer_stops(q, storage, now)
    _prune_records(q, now, active)


def _close_inactive_jobs(q: Queries, now: datetime, active: UUID | None) -> None:
    """Завершить отозванные или просроченные задания вне физически активного рендера."""
    for row in q.rows("SELECT * FROM report_jobs ORDER BY account_id,id"):
        if row["id"] == active:
            continue
        account = q.one(
            "SELECT deleted_at FROM accounts WHERE id=:id FOR UPDATE", id=row["account_id"]
        )
        if row["state"] in ACTIVE_REPORT_STATES:
            if not account or account["deleted_at"]:
                cancel(q, row["id"], now)
            elif now >= row["deadline_at"] or (
                row["attempt"] == 0 and now >= row["first_start_until"]
            ):
                finish(q, row["id"], now, "report_timeout")


def _remove_files(
    q: Queries, storage: Storage, now: datetime, active: UUID | None, *, renderer_stopped: bool
) -> None:
    """Удалить только файлы, для которых получено актуальное доказательство очистки."""
    # Полное чтение PG под service lock предшествует любому unlink.
    jobs = {str(row["id"]): row for row in q.rows("SELECT * FROM report_jobs")}
    for path in storage.root.iterdir():
        if _removable_file(path, jobs, now, active, renderer_stopped=renderer_stopped):
            path.unlink(missing_ok=True)


def _removable_file(
    path: Path,
    jobs: Mapping[str, RowMapping],
    now: datetime,
    active: UUID | None,
    *,
    renderer_stopped: bool,
) -> bool:
    """Проверить имя, активное задание и срок, не трогая действующий артефакт."""
    if path.suffix not in {PART_SUFFIX, PDF_SUFFIX} or path.is_symlink():
        return False
    try:
        job_text, key_text = path.stem.split(".")
        UUID(job_text)
        UUID(key_text)
    except ValueError:
        return False
    job = jobs.get(job_text)
    if job is None:
        return renderer_stopped
    if job["id"] == active:
        return False
    if (
        path.suffix == PDF_SUFFIX
        and job["state"] == "ready"
        and str(job["file_key"]) == key_text
        and now < job["access_until"]
    ):
        return False
    # Для подтверждённо закрытого задания ждать остановки чужого рендера не требуется.
    return renderer_stopped or job["state"] not in RENDERING_REPORT_STATES


def _expire_report_data(q: Queries, now: datetime, active: UUID | None) -> None:
    """Закрыть доступ к истёкшим PDF и убрать данные завершённых заданий."""
    q.execute(
        "UPDATE report_jobs SET state='expired',downloaded=false "
        "WHERE state='ready' AND access_until<=:now",
        now=now,
    )
    q.execute(
        "DELETE FROM report_snapshots p USING report_jobs j WHERE p.job_id=j.id "
        "AND j.state <> ALL(:states) "
        "AND (CAST(:active AS uuid) IS NULL OR j.id<>:active)",
        active=active,
        states=list(ACTIVE_REPORT_STATES),
    )
    q.execute(
        "UPDATE report_jobs SET parameters=NULL "
        "WHERE state <> ALL(:states) "
        "AND (CAST(:active AS uuid) IS NULL OR id<>:active)",
        active=active,
        states=list(ACTIVE_REPORT_STATES),
    )


def _confirm_transfer_stops(q: Queries, storage: Storage, now: datetime) -> None:
    """Отметить stop передачи только после неблокирующего захвата её inode."""
    for transfer in q.rows("SELECT id,generation FROM report_transfers WHERE stopped_at IS NULL"):
        try:
            lock = storage.transfer_lock(transfer["generation"])
        except BlockingIOError:
            continue
        with lock:
            q.execute(
                "UPDATE report_transfers SET stopped_at=:now WHERE id=:id",
                now=now,
                id=transfer["id"],
            )


def _prune_records(q: Queries, now: datetime, active: UUID | None) -> None:
    """Удалить истёкшие карточки после подтверждения остановки их передач."""
    q.execute(
        "DELETE FROM report_jobs j WHERE j.cleanup_at<=:now "
        "AND (CAST(:active AS uuid) IS NULL OR j.id<>:active) "
        "AND NOT EXISTS (SELECT 1 FROM report_transfers t "
        "WHERE t.job_id=j.id AND t.stopped_at IS NULL)",
        now=now,
        active=active,
    )
    q.execute(
        "DELETE FROM report_requests WHERE accepted_at<=:cutoff",
        cutoff=now - REPORT_QUOTA_RETENTION,
    )


def cleanup(engine: Engine, storage: Storage, now: datetime) -> None:
    """Подтвердить физический stop flock; завершённые чужие jobs очищаются независимо."""
    try:
        lock = storage.lock()
    except BlockingIOError:
        lock = None
    try:
        with Session(engine) as s, s.begin():
            q = Queries(s)
            control = locked_control(q)
            assert control is not None
            if lock:
                recover_renderer(q, control, now)
            _reconcile(q, storage, now, control, renderer_stopped=lock is not None)
            purge(q, now)
    finally:
        if lock:
            lock.__exit__(None, None, None)
