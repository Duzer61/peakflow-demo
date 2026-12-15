"""Атомарная запись заданий, зашифрованных конвертов и outbox."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text

from peakflow.auth.limits import CodeRecipient
from peakflow.db.queries import Queries
from peakflow.mail.limits import MAIL_SEND_WINDOW, MailKind
from peakflow.mail.templates import TemplateName
from peakflow.security.encryption import encrypt, mail_payload_key_id

# Держим в памяти только одну пачку зашифрованных конвертов.
MAIL_ENQUEUE_BATCH = 100


@dataclass(frozen=True, repr=False)
class Envelope:
    """Отправочный материал только в памяти сценария или в шифрованном payload."""

    address: str
    kind: MailKind
    account: UUID | None = None
    flow: UUID | None = None
    recipient: CodeRecipient | None = None
    generation: int | None = None
    code: str | None = None
    subject: str | None = None
    body: str | None = None
    admin_operation: UUID | None = None
    admin_recipient: UUID | None = None
    email_revision: str | None = None
    template: TemplateName | None = None


@dataclass(frozen=True, repr=False)
class QueueRows:
    """Параметры трёх вставок с общим ID задания."""

    job: dict[str, Any]
    payload: dict[str, Any]
    outbox: dict[str, Any]


def queue_rows(envelope: Envelope, now: datetime) -> QueueRows:
    """Связать шифротекст с ID и зафиксировать адрес и исходный срок."""
    identity = uuid4()
    return QueueRows(
        job={
            "id": identity,
            "account": envelope.account,
            "flow": envelope.flow,
            "recipient": envelope.recipient,
            "generation": envelope.generation,
            "kind": envelope.kind,
            "now": now,
            "until": now + MAIL_SEND_WINDOW[envelope.kind],
            "operation": envelope.admin_operation,
            "admin_recipient": envelope.admin_recipient,
        },
        payload={
            "id": identity,
            "key_id": mail_payload_key_id(),
            "payload": encrypt(
                {
                    "address": envelope.address,
                    "code": envelope.code,
                    "kind": envelope.kind,
                    "subject": envelope.subject,
                    "body": envelope.body,
                    "email_revision": envelope.email_revision,
                    "template": envelope.template,
                },
                str(identity),
            ),
        },
        outbox={"id": uuid4(), "mail": identity, "now": now},
    )


def enqueue_batch(q: Queries, now: datetime, envelopes: tuple[Envelope, ...]) -> None:
    """Вставить ограниченную пачку без SMTP и собственного commit."""
    if not envelopes:
        return
    rows = [queue_rows(envelope, now) for envelope in envelopes]
    q.session.execute(
        text(
            "INSERT INTO mail_jobs (id,account_id,flow_id,recipient,code_generation,"
            "kind,event_at,send_until,next_attempt_at,admin_operation_id,admin_recipient_id) "
            "VALUES (:id,:account,:flow,:recipient,:generation,:kind,:now,:until,:now,"
            ":operation,:admin_recipient)"
        ),
        [row.job for row in rows],
    )
    q.session.execute(
        text("INSERT INTO mail_payloads (job_id,key_id,ciphertext) VALUES (:id,:key_id,:payload)"),
        [row.payload for row in rows],
    )
    q.session.execute(
        text("INSERT INTO outbox (id,mail_id,available_at) VALUES (:id,:mail,:now)"),
        [row.outbox for row in rows],
    )
