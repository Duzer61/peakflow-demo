"""Почтовый исполнитель: claim до сети, guarded результат после неё."""

from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import Engine, RowMapping
from sqlalchemy.orm import Session

from peakflow.admin.journal import finish_mail
from peakflow.auth.limits import OTP_MAX_FAILURES
from peakflow.db.queries import Queries
from peakflow.mail.events import emit
from peakflow.mail.limits import (
    ATTEMPT_SECONDS,
    MAIL_CARD_TTL,
    MailState,
    SMTPOutcome,
    retry_delay,
)
from peakflow.security.encryption import decrypt


def finish(q: Queries, identity: UUID, now: datetime, state: MailState) -> None:
    """Завершить поручение и удалить отправочный материал в транзакции вызывающего."""
    job = q.one(
        "UPDATE mail_jobs SET state=:state,terminal_at=:now,cleanup_at=:cleanup "
        "WHERE id=:id AND state IN ('queued','sending') RETURNING admin_operation_id,attempt",
        state=state,
        now=now,
        cleanup=now + MAIL_CARD_TTL,
        id=identity,
    )
    if job is None:
        return
    if job["admin_operation_id"]:
        finish_mail(q, job["admin_operation_id"], state, job["attempt"])
    q.execute("DELETE FROM mail_payloads WHERE job_id=:id", id=identity)
    q.execute("DELETE FROM outbox WHERE mail_id=:id", id=identity)
    emit("mail_" + state)


def current_code(q: Queries, job: RowMapping, now: datetime) -> bool:
    """Проверить исходную generation/срок/владельца; notice от flow не зависит."""
    if job["kind"] != "code":
        return True
    return (
        q.one(
            "SELECT c.flow_id FROM auth_codes c JOIN auth_flows f ON f.id=c.flow_id "
            "LEFT JOIN accounts a ON a.id=f.account_id "
            "WHERE c.flow_id=:flow AND c.recipient=:recipient AND c.generation=:generation "
            "AND c.consumed_at IS NULL AND c.failures<:max_failures AND c.expires_at>:now "
            "AND f.state='code' AND f.expires_at>:now "
            "AND (f.account_id IS NULL OR (a.deleted_at IS NULL "
            "AND a.security_revision=f.security_revision))",
            flow=job["flow_id"],
            max_failures=OTP_MAX_FAILURES,
            recipient=job["recipient"],
            generation=job["code_generation"],
            now=now,
        )
        is not None
    )


def current_address(q: Queries, job: RowMapping, payload: dict[str, str | None]) -> bool:
    """Под account lock исключить и смену адреса с последующим возвратом."""
    revision = payload.get("email_revision")
    return (
        revision is not None
        and q.one(
            "SELECT id FROM accounts WHERE id=:id AND deleted_at IS NULL AND email=:address "
            "AND email_revision::text=:revision",
            id=job["admin_recipient_id"],
            address=payload.get("address"),
            revision=revision,
        )
        is not None
    )


class Worker:
    """Хранить зависимости без I/O; один run владеет только одной SMTP-попыткой."""

    def __init__(
        self,
        engine: Engine,
        sender: Callable[[dict[str, str | None]], SMTPOutcome],
        clock: Callable[[], datetime],
    ) -> None:
        """Сохранить engine, ограниченный транспорт и серверные часы."""
        self.engine, self.sender, self.clock = engine, sender, clock

    def run(self, identity: UUID) -> None:
        """Дубликат sending не отправляется; crash после claim считается unknown."""
        claimed = self._claim(identity)
        if claimed is None:
            return
        attempt, payload = claimed
        emit("mail_attempt_started")
        # Необработанное исключение sender не доказывает непринятие письма.
        try:
            outcome = self.sender(payload)
        except Exception:
            outcome = "unknown"
        self._record_outcome(identity, attempt, outcome)

    def _claim(self, identity: UUID) -> tuple[UUID, dict[str, str | None]] | None:
        """
        Проверить актуальность и вернуть ID попытки с данными после commit sending.

        Блокирует аккаунт, flow и поручение в установленном порядке.
        Отказы по сроку, актуальности или payload завершают поручение в этой же транзакции.
        """
        attempt = uuid4()
        with Session(self.engine) as session, session.begin():
            q = Queries(session)
            reference = q.one(
                "SELECT coalesce(admin_recipient_id,account_id) AS account_id,flow_id "
                "FROM mail_jobs WHERE id=:id",
                id=identity,
            )
            if reference:
                if reference["account_id"]:
                    q.one(
                        "SELECT id FROM accounts WHERE id=:id FOR UPDATE",
                        id=reference["account_id"],
                    )
                if reference["flow_id"]:
                    q.one(
                        "SELECT id FROM auth_flows WHERE id=:id FOR UPDATE", id=reference["flow_id"]
                    )
            job = q.one("SELECT * FROM mail_jobs WHERE id=:id FOR UPDATE", id=identity)
            if not job or job["state"] != "queued":
                return None
            now = self.clock()
            if now >= job["send_until"]:
                finish(q, identity, now, "expired")
                return None
            if not current_code(q, job, now):
                finish(q, identity, now, "cancelled")
                return None
            if job["next_attempt_at"] and now < job["next_attempt_at"]:
                return None
            raw = q.one("SELECT key_id,ciphertext FROM mail_payloads WHERE job_id=:id", id=identity)
            if not raw:
                finish(q, identity, now, "failed")
                return None
            try:
                payload = decrypt(bytes(raw["ciphertext"]), str(identity), key_id=raw["key_id"])
            except Exception:
                finish(q, identity, now, "failed")
                return None
            if job["admin_recipient_id"] and not current_address(q, job, payload):
                finish(q, identity, now, "cancelled")
                return None
            q.execute(
                "UPDATE mail_jobs SET state='sending',attempt=attempt+1,attempt_id=:attempt,"
                "attempt_started_at=:now,attempt_deadline_at=:deadline WHERE id=:id",
                id=identity,
                attempt=attempt,
                now=now,
                deadline=now + timedelta(seconds=ATTEMPT_SECONDS),
            )
            return attempt, payload

    def _record_outcome(self, identity: UUID, attempt: UUID, outcome: SMTPOutcome) -> None:
        """Зафиксировать исход своей попытки. Повтор допустим при доказанном непринятии."""
        now = self.clock()
        with Session(self.engine) as session, session.begin():
            q = Queries(session)
            job = q.one("SELECT * FROM mail_jobs WHERE id=:id FOR UPDATE", id=identity)
            if not job or job["state"] != "sending" or job["attempt_id"] != attempt:
                return
            next_at = now + retry_delay(job["attempt"])
            # Дедлайн относится к исходному событию, а не к восстановлению SMTP.
            if outcome == "temporary" and next_at < job["send_until"]:
                q.execute(
                    "UPDATE mail_jobs SET state='queued',next_attempt_at=:next WHERE id=:id",
                    id=identity,
                    next=next_at,
                )
                q.execute(
                    "UPDATE outbox SET available_at=:next WHERE mail_id=:id",
                    id=identity,
                    next=next_at,
                )
            else:
                finish(
                    q,
                    identity,
                    now,
                    outcome
                    if outcome in {"accepted", "failed"}
                    else "failed"
                    if outcome == "temporary"
                    else "unknown",
                )
