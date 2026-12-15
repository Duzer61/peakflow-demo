"""Журнал с устойчивыми ID и агрегированными исходами без адресов и текста."""

from datetime import datetime
from uuid import UUID, uuid4

from peakflow.accounts.roles import AccountRole
from peakflow.admin.limits import JOURNAL_TTL, JournalKind, MailJournalKind
from peakflow.db.queries import Queries
from peakflow.mail.limits import MailState


def record(
    q: Queries,
    now: datetime,
    kind: JournalKind,
    *,
    actor: UUID | None,
    target: UUID | None,
    old_role: AccountRole | None = None,
    new_role: AccountRole | None = None,
    pdf_exempt: bool | None = None,
) -> None:
    """Записать изменение в той же транзакции, что и действие."""
    q.execute(
        "INSERT INTO admin_journal "
        "(id,occurred_at,kind,source,actor_id,target_id,old_role,new_role,pdf_exempt) "
        "VALUES (:id,:now,:kind,:source,:actor,:target,:old_role,:new_role,:pdf_exempt)",
        id=uuid4(),
        now=now,
        kind=kind,
        source="admin" if actor else "terminal",
        actor=actor,
        target=target,
        old_role=old_role,
        new_role=new_role,
        pdf_exempt=pdf_exempt,
    )


def start_mail(
    q: Queries,
    now: datetime,
    operation: UUID,
    kind: MailJournalKind,
    actor: UUID,
    target: UUID | None,
    total: int,
) -> None:
    """Зафиксировать размер и ID операции перед записью заданий в общей транзакции."""
    q.execute(
        "INSERT INTO admin_journal (id,occurred_at,kind,source,actor_id,target_id,total,pending) "
        "VALUES (:id,:now,:kind,'admin',:actor,:target,:total,:total)",
        id=operation,
        now=now,
        kind=kind,
        actor=actor,
        target=target,
        total=total,
    )


def finish_mail(q: Queries, operation: UUID, state: MailState, attempts: int) -> None:
    """Перенести один исход под lock job до удаления содержимого и завершения транзакции."""
    accepted = state == "accepted"
    unknown = state == "unknown"
    # Истёкшее окно после известного отказа относится к ошибкам, а без claim — к пропускам.
    failed = state == "failed" or (state == "expired" and attempts > 0)
    q.execute(
        "UPDATE admin_journal SET pending=pending-1, accepted=accepted+:accepted, "
        "failed=failed+:failed, unknown=unknown+:unknown, skipped=skipped+:skipped WHERE id=:id",
        id=operation,
        accepted=int(accepted),
        failed=int(failed),
        unknown=int(unknown),
        skipped=int(not (accepted or failed or unknown)),
    )


def cleanup(q: Queries, now: datetime) -> None:
    """Убрать истёкшие записи после очистки связанных краткоживущих карточек."""
    q.execute(
        "DELETE FROM admin_journal j WHERE occurred_at<=:cutoff AND coalesce(pending,0)=0 "
        "AND NOT EXISTS (SELECT 1 FROM mail_jobs m WHERE m.admin_operation_id=j.id)",
        cutoff=now - JOURNAL_TTL,
    )
