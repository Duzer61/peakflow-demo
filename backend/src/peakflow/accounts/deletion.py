"""Немедленный отзыв доступа; физическая уборка адресуется только старым UUID."""

from datetime import datetime
from uuid import UUID

from peakflow.auth.flows import finish_flow
from peakflow.db.queries import Queries
from peakflow.errors import Rejected
from peakflow.reports.limits import REPORT_CARD_TTL


def delete(q: Queries, owner: UUID, now: datetime) -> None:
    """Под блокировками вызывающего отозвать доступ и сохранить отметку для копий."""
    row = q.one(
        "UPDATE accounts SET deleted_at=:now,purge_due_at=:due,"
        "security_revision=security_revision+1,activity_at=NULL,archived_activity_at=NULL "
        "WHERE id=:id "
        "AND deleted_at IS NULL AND role='user' RETURNING id",
        id=owner,
        now=now,
        due=now,
    )
    if row is None:
        raise Rejected("admin_target_protected")
    q.execute("DELETE FROM activity_events WHERE account_id=:id", id=owner)
    # Отметка коммитится вместе с отзывом доступа и остаётся после физической очистки.
    q.execute(
        "INSERT INTO backup_account_deletions (account_id, deleted_at) VALUES (:id, :now)",
        id=owner,
        now=now,
    )
    q.execute("UPDATE sessions SET revoked_at=:now WHERE account_id=:id", id=owner, now=now)
    for flow in q.rows("SELECT * FROM auth_flows WHERE account_id=:id FOR UPDATE", id=owner):
        finish_flow(q, now, flow, "cancelled")
    # Renderer/stream проверяют deleted_at. Файлы удаляет PDF-maintenance только
    # после физической остановки; здесь нельзя unlink открытый файл или snapshot.
    q.execute(
        "UPDATE report_jobs SET state='cancelled',terminal_at=:now,cleanup_at=:cleanup "
        "WHERE account_id=:id AND state IN ('queued','ready')",
        id=owner,
        now=now,
        cleanup=now + REPORT_CARD_TTL,
    )


def purge(q: Queries, now: datetime) -> None:
    """
    Удалить только tombstone UUID после остановки PDF и всех его передач.

    Вызывающий maintenance держит service lock. Notices имеют SET NULL FK и
    фиксированный зашифрованный адрес; удаление аккаунта их не перенаправляет.
    """
    for account in q.rows(
        "SELECT id FROM accounts WHERE deleted_at IS NOT NULL AND purge_due_at<=:now "
        "ORDER BY id FOR UPDATE SKIP LOCKED",
        now=now,
    ):
        owner = account["id"]
        busy = q.one(
            "SELECT id FROM service_control WHERE renderer_id IN "
            "(SELECT id FROM report_jobs WHERE account_id=:id) "
            "AND renderer_state<>'stopped'",
            id=owner,
        )
        transfers = q.rows(
            "SELECT id FROM report_transfers WHERE account_id=:id AND stopped_at IS NULL",
            id=owner,
        )
        if busy or transfers:
            continue
        q.execute("DELETE FROM accounts WHERE id=:id AND deleted_at IS NOT NULL", id=owner)
