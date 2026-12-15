"""Предпросмотр и принятие одиночного письма или снимка всей аудитории."""

import hmac
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from itertools import batched
from uuid import UUID, uuid4

from sqlalchemy import RowMapping

from peakflow.admin.journal import start_mail
from peakflow.admin.read import journal_entry, mail_result
from peakflow.contract.admin import AdminMailConfirm, AdminMailDraft
from peakflow.db.queries import Queries
from peakflow.errors import Rejected
from peakflow.mail.enqueue import MAIL_ENQUEUE_BATCH, Envelope, enqueue_batch
from peakflow.mail.templates import ACCOUNT_DELETED_BODY, ACCOUNT_DELETED_SUBJECT
from peakflow.security.primitives import canonical, mac
from peakflow.security.signing import sign, unsign

PREVIEW_PURPOSE = "admin_mail_v1"
PREVIEW_TTL = timedelta(minutes=20)


@dataclass(frozen=True, repr=False)
class Recipient:
    """ID и точный адрес из одной выборки существующих подтверждённых аккаунтов."""

    identity: UUID
    email: str
    email_revision: int


def audience(q: Queries, target: UUID | None) -> list[Recipient]:
    """Одна MVCC-выборка определяет и сверку, и очередь; регистрации ожидают следующий запуск."""
    rows = q.rows(
        "SELECT id,email,email_revision FROM accounts WHERE deleted_at IS NULL "
        "AND (CAST(:target AS uuid) IS NULL OR id=:target) ORDER BY id",
        target=target,
    )
    return [Recipient(row["id"], row["email"], row["email_revision"]) for row in rows]


def fingerprint(recipients: list[Recipient]) -> str:
    """Фиксировать пары UUID/адрес, чтобы равенство числа не заменяло сверку состава."""
    composition = sha256()
    for recipient in recipients:
        composition.update(
            canonical([str(recipient.identity), recipient.email, recipient.email_revision]).encode()
        )
        composition.update(b"\n")
    return mac("admin_mail_audience", composition.hexdigest()).hex()


def content(draft: AdminMailDraft) -> str:
    """Связать точное содержание и режим доставки без хранения черновика в БД."""
    return mac(
        "admin_mail_content",
        canonical([str(draft.target_id) if draft.target_id else None, draft.subject, draft.body]),
    ).hex()


def preview(
    actor: UUID, now: datetime, draft: AdminMailDraft, recipients: list[Recipient]
) -> dict[str, object]:
    """Подписать новый ID операции и отпечатки без записи письма или адресатов."""
    identity = uuid4()
    token = sign(
        {
            "purpose": PREVIEW_PURPOSE,
            "actor": str(actor),
            "id": str(identity),
            "expires": (now + PREVIEW_TTL).isoformat(),
            "content": content(draft),
            "audience": fingerprint(recipients),
        }
    )
    return {
        "operation_id": identity,
        "token": token,
        "count": len(recipients),
        "email": recipients[0].email if draft.target_id and recipients else None,
        "subject": draft.subject,
        "body": draft.body,
    }


def receipt(token: str, actor: UUID) -> tuple[UUID, datetime, str, str]:
    """Отклонить чужой или повреждённый контейнер до чтения либо записи операции."""
    try:
        value = unsign(token)
        if value.get("purpose") != PREVIEW_PURPOSE or value.get("actor") != str(actor):
            raise ValueError
        return (
            UUID(value["id"]),
            datetime.fromisoformat(value["expires"]),
            value["content"],
            value["audience"],
        )
    except KeyError, TypeError, ValueError:
        raise Rejected("admin_preview_invalid") from None


def replay(
    q: Queries, identity: UUID, now: datetime, original_content: str, draft: AdminMailDraft
) -> dict[str, object] | None:
    """Вернуть только уже принятую операцию с тем же подписанным содержанием."""
    if not hmac.compare_digest(original_content, content(draft)):
        return None
    existing = mail_result(q, identity, now)
    return {"operation": journal_entry(existing)} if existing else None


def envelopes(
    identity: UUID, draft: AdminMailDraft, recipients: list[Recipient]
) -> Iterator[Envelope]:
    """Передать в существующую очередь зафиксированные адреса и проверяемые UUID."""
    for recipient in recipients:
        yield Envelope(
            recipient.email,
            "admin_message",
            subject=draft.subject,
            body=draft.body,
            admin_operation=identity,
            admin_recipient=recipient.identity,
            email_revision=str(recipient.email_revision),
        )


def confirm(q: Queries, actor: UUID, now: datetime, draft: AdminMailConfirm) -> dict[str, object]:
    """После проверки роли принять операцию атомарно или вернуть свежий предпросмотр."""
    identity, expiry, original_content, original_audience = receipt(draft.token, actor)
    content_matches = hmac.compare_digest(original_content, content(draft))
    existing = replay(q, identity, now, original_content, draft)
    if existing:
        return existing
    recipients = audience(q, draft.target_id)
    if (
        expiry <= now
        or not content_matches
        or not hmac.compare_digest(original_audience, fingerprint(recipients))
    ):
        return {"preview": preview(actor, now, draft, recipients)}
    if not recipients:
        raise Rejected("admin_no_recipients")
    if draft.target_id is None and q.one(
        "SELECT id FROM admin_journal WHERE kind='broadcast' AND pending>0"
    ):
        raise Rejected("admin_broadcast_busy")
    start_mail(
        q,
        now,
        identity,
        "single_mail" if draft.target_id else "broadcast",
        actor,
        draft.target_id,
        len(recipients),
    )
    for batch in batched(envelopes(identity, draft, recipients), MAIL_ENQUEUE_BATCH, strict=False):
        enqueue_batch(q, now, batch)
    result = mail_result(q, identity, now)
    assert result is not None
    return {"operation": journal_entry(result)}


def deletion_notice(q: Queries, actor: UUID, now: datetime, target: RowMapping) -> None:
    """Записать уведомление в транзакции удаления, сохранив адрес для отправки после очистки."""
    operation = uuid4()
    start_mail(q, now, operation, "deletion_notice", actor, target["id"], 1)
    enqueue_batch(
        q,
        now,
        (
            Envelope(
                target["email"],
                "security_notice",
                account=target["id"],
                subject=ACCOUNT_DELETED_SUBJECT,
                body=ACCOUNT_DELETED_BODY,
                admin_operation=operation,
                template="account_deleted",
            ),
        ),
    )
