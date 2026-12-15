"""Почтовый исполнитель на отдельной синтетической схеме PostgreSQL."""

import smtplib
from datetime import datetime, timedelta
from functools import partial
from typing import NoReturn

import pytest
from sqlalchemy import Engine, text
from test_auth import NOW, Browser
from test_auth import engine as engine

from peakflow.auth.local import cleanup
from peakflow.auth.service import AuthService
from peakflow.mail.limits import RETRY_SECONDS, SMTPOutcome
from peakflow.mail.maintenance import dispatch
from peakflow.mail.transport import send
from peakflow.mail.worker import Worker

pytestmark = [pytest.mark.integration, pytest.mark.allow_hosts(["127.0.0.1"])]


def smtp_failure(error: Exception, *args: object, **kwargs: object) -> NoReturn:
    """Внедрить сетевой сбой, не открывая соединение и не выводя payload."""
    raise error


@pytest.mark.parametrize("failure", [ConnectionRefusedError, TimeoutError])
def test_transport_outage_preserves_job_for_scheduled_recovery(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, failure: type[Exception]
) -> None:
    b = Browser(AuthService(engine))
    b.call("session")
    b.start()
    with engine.connect() as db:
        identity = db.scalar(text("SELECT id FROM mail_jobs"))
    with monkeypatch.context() as unavailable:
        unavailable.setattr(smtplib, "SMTP", partial(smtp_failure, failure()))
        Worker(engine, send, lambda: NOW).run(identity)
    with engine.connect() as db:
        job = db.execute(
            text("SELECT state,attempt,next_attempt_at,send_until FROM mail_jobs")
        ).one()
        assert job.state == "queued"
        assert job.attempt == 1
        assert job.next_attempt_at == NOW + timedelta(seconds=RETRY_SECONDS)
        assert job.send_until == NOW + timedelta(minutes=2)
        assert db.scalar(text("SELECT count(*) FROM mail_payloads")) == 1
        assert db.scalar(text("SELECT count(*) FROM outbox")) == 1
    published: list[str] = []
    dispatch(engine, published.append, NOW)
    assert published == []
    recovered_at = NOW + timedelta(seconds=RETRY_SECONDS)
    dispatch(engine, published.append, recovered_at)
    assert published == [str(identity)]
    Worker(engine, send, lambda: recovered_at).run(identity)
    Worker(engine, send, lambda: recovered_at).run(identity)
    with engine.connect() as db:
        assert db.execute(text("SELECT state,attempt FROM mail_jobs")).one() == ("accepted", 2)
        assert db.scalar(text("SELECT count(*) FROM mail_payloads")) == 0
        assert db.scalar(text("SELECT count(*) FROM outbox")) == 0


def test_transport_lost_data_reply_cannot_requeue(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = Browser(AuthService(engine))
    b.call("session")
    b.start()
    with engine.connect() as db:
        identity = db.scalar(text("SELECT id FROM mail_jobs"))
    monkeypatch.setattr(smtplib.SMTP, "data", partial(smtp_failure, TimeoutError()))
    Worker(engine, send, lambda: NOW).run(identity)
    published: list[str] = []
    dispatch(engine, published.append, NOW + timedelta(seconds=RETRY_SECONDS))
    assert published == []
    Worker(engine, send, lambda: NOW + timedelta(seconds=RETRY_SECONDS)).run(identity)
    with engine.connect() as db:
        assert db.execute(text("SELECT state,attempt FROM mail_jobs")).one() == ("unknown", 1)
        assert db.scalar(text("SELECT count(*) FROM mail_payloads")) == 0
        assert db.scalar(text("SELECT count(*) FROM outbox")) == 0


class Sender:
    """Контролируемый исход без реального SMTP и вывода содержимого."""

    def __init__(self, outcome: SMTPOutcome = "accepted") -> None:
        self.outcome = outcome
        self.calls = 0

    def __call__(self, payload: dict[str, str | None]) -> SMTPOutcome:
        self.calls += 1
        return self.outcome


def test_duplicate_message_only_sends_once(engine: Engine) -> None:
    b = Browser(AuthService(engine))
    b.call("session")
    b.start()
    sender = Sender()
    worker = Worker(engine, sender, lambda: NOW)
    with engine.connect() as db:
        identity = db.scalar(text("SELECT id FROM mail_jobs"))
    worker.run(identity)
    worker.run(identity)
    assert sender.calls == 1
    with engine.connect() as db:
        assert db.scalar(text("SELECT state FROM mail_jobs")) == "accepted"
        assert db.scalar(text("SELECT count(*) FROM mail_payloads")) == 0


def test_temporary_rejection_retries_but_unknown_does_not(engine: Engine) -> None:
    b = Browser(AuthService(engine))
    b.call("session")
    b.start()
    sender = Sender("temporary")
    with engine.connect() as db:
        identity = db.scalar(text("SELECT id FROM mail_jobs"))
    Worker(engine, sender, lambda: NOW).run(identity)
    Worker(engine, sender, lambda: NOW).run(identity)
    assert sender.calls == 1
    sender.outcome = "unknown"
    Worker(engine, sender, lambda: NOW + timedelta(seconds=15)).run(identity)
    Worker(engine, sender, lambda: NOW + timedelta(seconds=30)).run(identity)
    assert sender.calls == 2
    with engine.connect() as db:
        assert db.scalar(text("SELECT state FROM mail_jobs")) == "unknown"
        assert db.scalar(text("SELECT count(*) FROM mail_payloads")) == 0


def test_cancelled_or_expired_code_is_never_sent(engine: Engine) -> None:
    b = Browser(AuthService(engine))
    b.call("session")
    flow = b.start()
    b.mutate("flowCancel", "flow_cancel", target=flow["id"])
    sender = Sender()
    with engine.connect() as db:
        identity = db.scalar(text("SELECT id FROM mail_jobs"))
    Worker(engine, sender, lambda: NOW).run(identity)
    cleanup(engine, NOW + timedelta(minutes=3))
    Worker(engine, sender, lambda: NOW + timedelta(minutes=3)).run(identity)
    assert sender.calls == 0


def test_crash_after_claim_is_unknown_without_second_send(engine: Engine) -> None:
    from peakflow.mail.maintenance import cleanup as mail_cleanup

    b = Browser(AuthService(engine))
    b.call("session")
    b.start()
    with engine.begin() as db:
        identity = db.scalar(text("SELECT id FROM mail_jobs"))
        db.execute(
            text("UPDATE mail_jobs SET state='sending',attempt=1,attempt_deadline_at=:now"),
            {"now": NOW},
        )
    mail_cleanup(engine, NOW)
    sender = Sender()
    Worker(engine, sender, lambda: NOW).run(identity)
    assert sender.calls == 0
    with engine.connect() as db:
        assert db.scalar(text("SELECT state FROM mail_jobs")) == "unknown"
        assert db.scalar(text("SELECT count(*) FROM mail_payloads")) == 0


def test_notice_survives_account_delete_and_purge(engine: Engine) -> None:
    from sqlalchemy.orm import Session
    from test_auth import PASSWORD, registered

    from peakflow.accounts.deletion import purge
    from peakflow.auth.mail import enqueue
    from peakflow.db.queries import Queries

    b, _ = registered(engine)
    owner = b.call("account")["id"]
    with Session(engine) as session, session.begin():
        enqueue(Queries(session), NOW, "person@example.invalid", owner)
    b.mutate("accountDelete", "account_delete", {"current_password": PASSWORD})
    with Session(engine) as session, session.begin():
        purge(Queries(session), NOW)
    sender = Sender()
    with engine.connect() as db:
        identity = db.scalar(text("SELECT id FROM mail_jobs WHERE kind='security_notice'"))
        assert db.scalar(text("SELECT count(*) FROM accounts")) == 0
    Worker(engine, sender, lambda: NOW).run(identity)
    assert sender.calls == 1


class BlockingSender(Sender):
    """Удержать сеть после claim, чтобы доставить тот же ID параллельно."""

    def __init__(self) -> None:
        from threading import Event

        super().__init__()
        self.started = Event()
        self.release = Event()

    def __call__(self, payload: dict[str, str | None]) -> SMTPOutcome:
        self.calls += 1
        self.started.set()
        assert self.release.wait(5)
        return "accepted"


def test_parallel_duplicate_does_not_overlap_smtp(engine: Engine) -> None:
    from concurrent.futures import ThreadPoolExecutor

    b = Browser(AuthService(engine))
    b.call("session")
    b.start()
    sender = BlockingSender()
    worker = Worker(engine, sender, lambda: NOW)
    with engine.connect() as db:
        identity = db.scalar(text("SELECT id FROM mail_jobs"))
    with ThreadPoolExecutor(2) as pool:
        running = pool.submit(worker.run, identity)
        assert sender.started.wait(5)
        worker.run(identity)
        sender.release.set()
        running.result(timeout=5)
    assert sender.calls == 1


def test_consumed_code_and_expired_send_window_do_not_send(engine: Engine) -> None:
    from test_auth import registered

    b, _ = registered(engine)
    sender = Sender()
    with engine.connect() as db:
        identity = db.scalar(text("SELECT id FROM mail_jobs LIMIT 1"))
    Worker(engine, sender, lambda: NOW).run(identity)
    b.now += timedelta(seconds=61)
    b.start("expired@example.invalid")
    with engine.connect() as db:
        identity = db.scalar(text("SELECT id FROM mail_jobs WHERE state='queued' LIMIT 1"))
    Worker(engine, sender, lambda: NOW + timedelta(minutes=4)).run(identity)
    assert sender.calls == 0


def test_transient_budget_does_not_extend_original_window(engine: Engine) -> None:
    b = Browser(AuthService(engine))
    b.call("session")
    b.start()
    sender = Sender("temporary")
    with engine.connect() as db:
        identity = db.scalar(text("SELECT id FROM mail_jobs"))
    for seconds in (0, 15, 45, 105, 120):
        moment = NOW + timedelta(seconds=seconds)
        Worker(engine, sender, partial(datetime.fromisoformat, moment.isoformat())).run(identity)
    assert sender.calls == 4
    with engine.connect() as db:
        assert db.scalar(text("SELECT state FROM mail_jobs")) == "failed"
        assert db.scalar(text("SELECT send_until FROM mail_jobs")) == NOW + timedelta(minutes=2)
        assert db.scalar(text("SELECT count(*) FROM mail_payloads")) == 0


def test_notice_retries_back_off_and_recover_after_longer_outage(engine: Engine) -> None:
    from sqlalchemy.orm import Session

    from peakflow.auth.mail import enqueue
    from peakflow.db.queries import Queries

    with Session(engine) as session, session.begin():
        enqueue(Queries(session), NOW, "person@example.invalid", None)
    with engine.connect() as db:
        identity = db.scalar(text("SELECT id FROM mail_jobs"))
    sender = Sender("temporary")
    # Каждое ожидание проверяется независимо от алгоритма расчёта задержки.
    for attempt, (seconds, next_seconds) in enumerate(
        [(0, 15), (15, 45), (45, 105), (105, 225), (225, 465), (465, 765), (765, 1065)],
        start=1,
    ):
        moment = NOW + timedelta(seconds=seconds)
        Worker(engine, sender, partial(datetime.fromisoformat, moment.isoformat())).run(identity)
        with engine.connect() as db:
            job = db.execute(
                text("SELECT state,attempt,next_attempt_at,send_until FROM mail_jobs")
            ).one()
            assert job.state == "queued"
            assert job.attempt == attempt
            assert job.next_attempt_at == NOW + timedelta(seconds=next_seconds)
            assert job.send_until == NOW + timedelta(days=1)
            assert db.scalar(text("SELECT count(*) FROM mail_payloads")) == 1
        too_early = NOW + timedelta(seconds=next_seconds - 1)
        Worker(engine, sender, partial(datetime.fromisoformat, too_early.isoformat())).run(identity)
        assert sender.calls == attempt
    sender.outcome = "accepted"
    recovered_at = NOW + timedelta(seconds=1065)
    Worker(engine, sender, lambda: recovered_at).run(identity)
    assert sender.calls == 8
    with engine.connect() as db:
        assert db.scalar(text("SELECT state FROM mail_jobs")) == "accepted"
        assert db.scalar(text("SELECT count(*) FROM mail_payloads")) == 0
        assert db.scalar(text("SELECT count(*) FROM outbox")) == 0


def test_real_redis_prefork_mailpit_and_warm_stop(engine: Engine) -> None:
    import os
    import subprocess
    import sys
    import time
    from pathlib import Path
    from uuid import uuid4

    from celery import Celery  # type: ignore[import-untyped]

    from peakflow.config import Settings
    from peakflow.mail.maintenance import dispatch

    b = Browser(AuthService(engine))
    b.call("session")
    b.start()
    with engine.connect() as db:
        schema = db.scalar(text("SELECT current_schema()"))
        identity = db.scalar(text("SELECT id FROM mail_jobs"))
    queue = "mail-probe-" + uuid4().hex
    client = Celery("mail-test", broker=Settings("test").redis_url, backend=None)
    sender = BrokerSender(client, queue)
    process = subprocess.Popen(
        [
            sys.executable,
            str(Path(__file__).parents[1] / "mail_worker.py"),
            schema,
            NOW.isoformat(),
            queue,
        ],
        env={"PATH": os.defpath, "PEAKFLOW_RUNTIME": "test"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        dispatch(engine, sender, NOW)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            with engine.connect() as db:
                state = db.scalar(
                    text("SELECT state FROM mail_jobs WHERE id=:id"), {"id": identity}
                )
            if state == "accepted":
                break
            time.sleep(0.1)
        assert state == "accepted"
        process.terminate()
        assert process.wait(timeout=10) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        client.close()


class BrokerSender:
    """Публиковать только ID в уникальную тестовую очередь реального Redis."""

    def __init__(self, client: object, queue: str) -> None:
        from typing import Any, cast

        self.client = cast(Any, client)
        self.queue = queue

    def __call__(self, identity: str) -> None:
        self.client.send_task(
            "synthetic.mail", args=[identity], queue=self.queue, ignore_result=True
        )
