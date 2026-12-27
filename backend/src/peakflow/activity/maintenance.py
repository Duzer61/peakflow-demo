"""Фоновое хранение последних дат и ограниченная уборка журнала."""

from datetime import datetime

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from peakflow.activity.limits import (
    CLEANUP_BATCH_SIZE,
    CLEANUP_INTERVAL,
    ActivityPeriod,
    window_start,
)
from peakflow.config import POSTGRES_LOCK_TIMEOUT_MS, POSTGRES_STATEMENT_TIMEOUT_MS
from peakflow.db.queries import Queries


def cleanup(engine: Engine, now: datetime) -> None:
    """
    Выполнить одну порцию в наступившем или продолжающемся суточном цикле.

    Расписание хранится в БД, чтобы перезапуск обслуживания не начинал новый
    цикл. Неудачная транзакция сохраняет расписание и строки для повторной попытки.
    """
    with Session(engine) as session, session.begin():
        session.execute(text(f"SET LOCAL lock_timeout='{POSTGRES_LOCK_TIMEOUT_MS}ms'"))
        session.execute(text(f"SET LOCAL statement_timeout='{POSTGRES_STATEMENT_TIMEOUT_MS}ms'"))
        q = Queries(session)
        schedule = q.one(
            "SELECT next_start_at, draining FROM activity_cleanup "
            "WHERE draining OR next_start_at IS NULL OR next_start_at<=:now FOR UPDATE",
            now=now,
        )
        if schedule is None:
            return
        draining = _prune(q, window_start(now, ActivityPeriod.MONTH))
        next_start = schedule["next_start_at"] if schedule["draining"] else now + CLEANUP_INTERVAL
        q.execute(
            "UPDATE activity_cleanup SET next_start_at=:next_start, draining=:draining",
            next_start=next_start,
            draining=draining,
        )


def _prune(q: Queries, cutoff: datetime) -> bool:
    """
    Сохранить даты и удалить порцию в транзакции расписания.

    Порядок блокировки аккаунтов согласован с их удалением и записью событий.
    Выборка использует индекс времени. Исторический максимум берётся из
    реально удалённых строк за вычетом отмен, затем проверяется остаток.
    Материализация ключей после блокировок исключает повторную сверку всей
    порции аккаунтов для каждой удаляемой строки в планах PostgreSQL 16.
    """
    result = q.one(
        """
        WITH picked AS MATERIALIZED (
            SELECT account_id, kind, operation_id FROM activity_events
            WHERE occurred_at < :cutoff
            ORDER BY occurred_at, account_id, kind, operation_id
            LIMIT :batch
        ), locked AS MATERIALIZED (
            SELECT id FROM accounts WHERE id IN (SELECT account_id FROM picked)
            ORDER BY id FOR UPDATE
        ), eligible AS MATERIALIZED (
            SELECT p.account_id, p.kind, p.operation_id FROM picked p
            JOIN locked a ON a.id=p.account_id
        ), removed AS (
            DELETE FROM activity_events e USING eligible p
            WHERE (e.account_id, e.kind, e.operation_id) =
                (p.account_id, p.kind, p.operation_id)
            RETURNING e.account_id, e.occurred_at, e.cancelled
        ), archived AS (
            SELECT account_id, max(occurred_at) AS latest FROM removed
            WHERE NOT cancelled GROUP BY account_id
        ), updated AS (
            UPDATE accounts a
            SET archived_activity_at=greatest(a.archived_activity_at, archived.latest)
            FROM archived WHERE a.id=archived.account_id
        )
        SELECT count(*) AS selected FROM picked
        """,
        cutoff=cutoff,
        batch=CLEANUP_BATCH_SIZE,
    )
    assert result is not None
    return (
        result["selected"] == CLEANUP_BATCH_SIZE
        and q.one(
            "SELECT 1 FROM activity_events WHERE occurred_at < :cutoff LIMIT 1", cutoff=cutoff
        )
        is not None
    )
