"""Короткая попытка записи активности после коммита основной операции."""

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from peakflow.db.queries import Queries

type MeasurementActivityKind = Literal[
    "measurement_create", "measurement_update", "measurement_delete"
]
type ActivityKind = MeasurementActivityKind | Literal["report_ready"]
# Статистика не должна заметно задерживать доставку основного результата.
ACTIVITY_LOCK_TIMEOUT_MS = 250
ACTIVITY_STATEMENT_TIMEOUT_MS = 1000


@dataclass(frozen=True, slots=True)
class Event:
    """Только ключ подтверждённой операции и время её эффекта."""

    account_id: UUID
    kind: ActivityKind
    operation_id: UUID
    occurred_at: datetime


def record(engine: Engine, event: Event, *, cancelled: bool = False) -> None:
    """
    Сериализовать запись с удалением аккаунта и уборкой через строку аккаунта.

    Отмена может опередить запись удаления: строка с тем же ключом блокирует
    повторный учёт. Ошибка отдельной транзакции не меняет подтверждённый результат.
    """
    try:
        with Session(engine) as session, session.begin():
            session.execute(text(f"SET LOCAL lock_timeout='{ACTIVITY_LOCK_TIMEOUT_MS}ms'"))
            session.execute(
                text(f"SET LOCAL statement_timeout='{ACTIVITY_STATEMENT_TIMEOUT_MS}ms'")
            )
            q = Queries(session)
            if (
                q.one(
                    "SELECT id FROM accounts WHERE id=:id AND deleted_at IS NULL FOR UPDATE",
                    id=event.account_id,
                )
                is None
            ):
                return
            if cancelled:
                _cancel(q, event)
            else:
                _insert(q, event)
    except Exception:
        logging.getLogger(__name__).warning("activity_write_failed")


def _insert(q: Queries, event: Event) -> None:
    """Обновить дату только для нового ключа, сохраняя максимум при задержке записей."""
    q.execute(
        """
        WITH inserted AS (
            INSERT INTO activity_events (account_id, kind, operation_id, occurred_at)
            VALUES (:owner, :kind, :operation, :occurred_at)
            ON CONFLICT DO NOTHING
            RETURNING occurred_at
        )
        UPDATE accounts SET activity_at=greatest(activity_at, inserted.occurred_at)
        FROM inserted WHERE id=:owner
        """,
        owner=event.account_id,
        kind=event.kind,
        operation=event.operation_id,
        occurred_at=event.occurred_at,
    )


def _cancel(q: Queries, event: Event) -> None:
    """Исключить удаление и восстановить максимум истории, включая строки до уборки."""
    q.execute(
        """
        INSERT INTO activity_events (account_id, kind, operation_id, occurred_at, cancelled)
        VALUES (:owner, 'measurement_delete', :operation, :occurred_at, true)
        ON CONFLICT (account_id, kind, operation_id) DO UPDATE SET cancelled=true
        """,
        owner=event.account_id,
        operation=event.operation_id,
        occurred_at=event.occurred_at,
    )
    # Просроченная строка до физической уборки всё ещё участвует в дате за всё время.
    q.execute(
        """
        UPDATE accounts SET activity_at=greatest(archived_activity_at, (
            SELECT max(occurred_at) FROM activity_events
            WHERE account_id=:owner AND NOT cancelled
        )) WHERE id=:owner
        """,
        owner=event.account_id,
    )
