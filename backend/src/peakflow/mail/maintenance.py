"""Доставка UUID через outbox и уборка почтовых сроков без содержимого писем."""

from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from peakflow.admin.journal import cleanup as cleanup_journal
from peakflow.db.queries import Queries
from peakflow.mail.limits import ATTEMPT_SECONDS, MailKind
from peakflow.mail.worker import finish


def cleanup(engine: Engine, now: datetime) -> None:
    """Истёкший sending становится unknown и никогда не возвращается в очередь."""
    with Session(engine) as session, session.begin():
        q = Queries(session)
        for job in q.rows(
            "SELECT id,state FROM mail_jobs WHERE "
            "(state='sending' AND coalesce(attempt_deadline_at, "
            "event_at + :attempt_ttl)<=:now) OR "
            "(state='queued' AND send_until<=:now) "
            "ORDER BY admin_operation_id,id FOR UPDATE SKIP LOCKED",
            now=now,
            attempt_ttl=timedelta(seconds=ATTEMPT_SECONDS),
        ):
            finish(q, job["id"], now, "unknown" if job["state"] == "sending" else "expired")
        q.execute("DELETE FROM mail_jobs WHERE cleanup_at<=:now", now=now)
        cleanup_journal(q, now)


# Lease защищает захват до публикации. Повторная доставка восстанавливает
# поручение при потере брокером сообщения.
OUTBOX_LEASE = timedelta(seconds=30)
OUTBOX_REPUBLISH_DELAY = timedelta(seconds=30)
# Для массовой рассылки есть отдельная квота публикации. Она не занимает
# слоты кодов, служебных уведомлений и одиночных писем.
OUTBOX_BATCHES: tuple[tuple[MailKind, bool, int], ...] = (
    ("code", False, 8),
    ("security_notice", False, 2),
    ("admin_message", False, 2),
    ("admin_message", True, 8),
)


def dispatch(
    engine: Engine,
    publish: Callable[[str], None],
    now: datetime,
    *,
    publish_bulk: Callable[[str], None] | None = None,
) -> None:
    """Держать отдельные пачки outbox и опубликовать bulk после обычных писем."""
    with Session(engine) as session, session.begin():
        q = Queries(session)
        rows = []
        for kind, bulk, limit in OUTBOX_BATCHES:
            rows.extend(
                q.rows(
                    "SELECT o.id,o.mail_id,:bulk AS bulk FROM outbox o "
                    "JOIN mail_jobs j ON j.id=o.mail_id "
                    "LEFT JOIN admin_journal a ON a.id=j.admin_operation_id "
                    "WHERE j.kind=:kind AND j.state='queued' AND j.send_until>:now "
                    "AND (a.kind IS NOT DISTINCT FROM 'broadcast')=:bulk "
                    "AND j.next_attempt_at<=:now AND o.available_at<=:now "
                    "AND (o.leased_until IS NULL OR o.leased_until<=:now) "
                    "ORDER BY j.event_at,j.id LIMIT :limit FOR UPDATE OF o SKIP LOCKED",
                    now=now,
                    kind=kind,
                    bulk=bulk,
                    limit=limit,
                )
            )
        for row in rows:
            q.execute(
                "UPDATE outbox SET leased_until=:lease,attempts=attempts+1 WHERE id=:id",
                id=row["id"],
                lease=now + OUTBOX_LEASE,
            )
    for row in rows:
        sender = publish_bulk if row["bulk"] and publish_bulk is not None else publish
        sender(str(row["mail_id"]))
        with Session(engine) as session, session.begin():
            Queries(session).execute(
                "UPDATE outbox SET published_at=:now,available_at=:next WHERE id=:id",
                id=row["id"],
                now=now,
                next=now + OUTBOX_REPUBLISH_DELAY,
            )
