"""Атомарная запись поручения; транспорт и повторы находятся в peakflow.mail."""

from datetime import datetime
from typing import Any

from peakflow.auth.limits import CodeRecipient, FlowPurpose
from peakflow.db.queries import Queries
from peakflow.mail.enqueue import Envelope, enqueue_batch
from peakflow.mail.limits import MAIL_CARD_TTL
from peakflow.mail.templates import TemplateName


def code_template(purpose: FlowPurpose, recipient: CodeRecipient) -> TemplateName:
    """Выбрать подпись к уже определённому назначению и адресу кода."""
    if purpose == "registration":
        return "registration_code"
    if purpose == "recovery":
        return "recovery_code"
    return "new_email_code" if recipient == "new" else "old_email_code"


def enqueue(
    repo: Queries,
    now: datetime,
    address: str,
    account: Any,
    flow: Any = None,
    recipient: CodeRecipient | None = None,
    generation: int | None = None,
    code: str | None = None,
    *,
    template: TemplateName | None = None,
) -> None:
    """
    Создать job, зашифрованный payload и outbox в транзакции сценария.

    Код получает окно отправки от выдачи, notice — от события; получатель
    и имя шаблона фиксируются внутри AEAD с привязкой к ID job. Нет SMTP или
    собственного commit: откат сценария удаляет и всё поручение.
    """
    enqueue_batch(
        repo,
        now,
        (
            Envelope(
                address,
                "code" if code is not None else "security_notice",
                account=account,
                flow=flow,
                recipient=recipient,
                generation=generation,
                code=code,
                template=template,
            ),
        ),
    )


def cancel_codes(
    repo: Queries, now: datetime, flow: Any, recipient: CodeRecipient | None = None
) -> None:
    """Отмена кода не затрагивает уже созданные security-notices."""
    repo.execute(
        "DELETE FROM mail_payloads WHERE job_id IN (SELECT id FROM mail_jobs "
        "WHERE flow_id=:flow AND kind='code' "
        "AND (CAST(:recipient AS text) IS NULL OR recipient=:recipient))",
        flow=flow,
        recipient=recipient,
    )
    repo.execute(
        "UPDATE mail_jobs SET state='cancelled',terminal_at=:now,cleanup_at=:cleanup "
        "WHERE flow_id=:flow AND kind='code' AND state='queued' "
        "AND (CAST(:recipient AS text) IS NULL OR recipient=:recipient)",
        flow=flow,
        recipient=recipient,
        now=now,
        cleanup=now + MAIL_CARD_TTL,
    )
