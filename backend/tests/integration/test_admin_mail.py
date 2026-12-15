"""Снимок адресатов, идемпотентность, гонки и устойчивые почтовые итоги."""

import time
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from functools import partial
from unittest.mock import Mock
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import Engine, text
from test_admin import API, AdminBrowser, owner, seed
from test_auth import PASSWORD
from test_auth import engine as engine
from test_mail import Sender

from peakflow.admin.limits import JOURNAL_TTL
from peakflow.contract.admin import BROADCAST_PHRASE
from peakflow.mail.limits import MAIL_CARD_TTL, RETRY_SECONDS
from peakflow.mail.maintenance import cleanup, dispatch
from peakflow.mail.transport import send
from peakflow.mail.worker import Worker

pytestmark = [pytest.mark.integration, pytest.mark.allow_hosts(["127.0.0.1"])]
PREVIEW = "/admin/mail/preview"
CONFIRM = "/admin/mail/confirm"
MAILPIT_HTTP = "http://127.0.0.1:58026"
# SMTP-принятие предшествует появлению письма в поисковом индексе Mailpit.
MAILPIT_INDEX_WAIT_SECONDS = 3
MAILPIT_INDEX_POLL_SECONDS = 0.05


def draft(target: UUID | None = None, subject: str = "Synthetic message") -> dict[str, object]:
    """Маркер темы и тела служит также для контроля приватности журнала."""
    return {
        "target_id": str(target) if target else None,
        "subject": subject,
        "body": "Synthetic private body",
    }


def payload(
    data: Mapping[str, object], preview: Mapping[str, object], *, single: bool = False
) -> dict[str, object]:
    """Подтвердить точный черновик и подписанный сервером предпросмотр."""
    return {
        **data,
        "token": preview["token"],
        "phrase": None if single else BROADCAST_PHRASE,
        "current_password": None if single else PASSWORD,
    }


def change_address(engine: Engine, identity: UUID, email: str) -> None:
    """Смоделировать уже зафиксированное подтверждение нового адреса."""
    with engine.begin() as db:
        db.execute(
            text(
                "UPDATE accounts SET email=:email,email_key=:email,email_revision=email_revision+1 "
                "WHERE id=:id"
            ),
            {"email": email, "id": identity},
        )


def mail_jobs(engine: Engine, operation: str) -> dict[UUID, UUID]:
    with engine.connect() as db:
        return dict(
            db.execute(
                text("SELECT admin_recipient_id,id FROM mail_jobs WHERE admin_operation_id=:id"),
                {"id": operation},
            ).all()
        )


def test_same_count_changed_membership_address_content_and_token_binding(engine: Engine) -> None:
    browser, _ = owner(engine)
    target = seed(engine, "previous@example.invalid")
    other, _ = owner(engine, "another@example.invalid")
    message = draft()
    before = browser.post(PREVIEW, message).json()
    body = payload(message, before)
    assert other.post(CONFIRM, body).json()["code"] == "admin_preview_invalid"
    assert (
        browser.post(CONFIRM, {**body, "phrase": "WRONG"}).json()["code"]
        == "admin_confirmation_required"
    )
    assert (
        browser.post(
            CONFIRM,
            {
                **body,
                "current_password": "Wrong synthetic phrase 2026",
            },
        ).json()["code"]
        == "credentials_invalid"
    )
    with engine.begin() as db:
        db.execute(text("UPDATE accounts SET deleted_at=now() WHERE id=:id"), {"id": target})
    replacement = seed(engine, "replacement@example.invalid")
    stale = browser.post(CONFIRM, body).json()
    assert not stale["operation"] and stale["preview"]["count"] == before["count"]
    change_address(engine, replacement, "updated@example.invalid")
    changed = browser.post(CONFIRM, payload(message, stale["preview"])).json()
    assert not changed["operation"] and changed["preview"]["count"] == before["count"]
    new_draft = {**message, "subject": "Another synthetic topic"}
    edited = browser.post(CONFIRM, payload(new_draft, changed["preview"])).json()
    assert not edited["operation"] and edited["preview"]["subject"] == new_draft["subject"]
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM mail_jobs")) == 0


def test_single_address_refresh_empty_preview_and_replay(engine: Engine) -> None:
    browser, _ = owner(engine)
    target = seed(engine, "single@example.invalid")
    message = draft(target)
    before = browser.post(PREVIEW, message).json()
    assert before["email"] == "single@example.invalid"
    change_address(engine, target, "current@example.invalid")
    updated = browser.post(CONFIRM, payload(message, before, single=True)).json()
    assert updated["preview"]["email"] == "current@example.invalid" and not updated["operation"]
    body = payload(message, updated["preview"], single=True)
    operation = browser.post(CONFIRM, body).json()["operation"]
    assert browser.post(CONFIRM, body).json()["operation"] == operation
    assert browser.client.get(f"{API}/admin/users/{target}").json()["last_mail"] == operation
    missing = draft(uuid4())
    empty = browser.post(PREVIEW, missing).json()
    assert empty["count"] == 0 and empty["email"] is None
    assert (
        browser.post(CONFIRM, payload(missing, empty, single=True)).json()["code"]
        == "admin_no_recipients"
    )


def test_concurrent_broadcasts_idempotent_and_continue_after_revocation(engine: Engine) -> None:
    boss, _ = owner(engine)
    email = "broadcast-admin@example.invalid"
    initiator = seed(engine, email)
    address = f"/admin/users/{initiator}/role"
    role = {"email": email, "current_password": PASSWORD, "role": "admin"}
    assert boss.request("PUT", address, role).status_code == 200
    admin = AdminBrowser(engine)
    admin.login(email)
    message = draft()
    first = payload(message, admin.post(PREVIEW, message).json())
    with ThreadPoolExecutor(max_workers=2) as pool:
        left = pool.submit(admin.post, CONFIRM, first)
        right = pool.submit(admin.post, CONFIRM, first)
        a, b = left.result(), right.result()
    assert a.status_code == b.status_code == 200
    accepted = a.json()["operation"]
    assert accepted == b.json()["operation"]
    assert admin.overview().json()["broadcast"]["id"] == accepted["id"]
    other = payload(message, boss.post(PREVIEW, message).json())
    assert boss.post(CONFIRM, other).json()["code"] == "admin_broadcast_busy"
    assert boss.request("PUT", address, {**role, "role": "user"}).status_code == 200
    assert admin.post(CONFIRM, first).status_code == 403
    worker = Worker(engine, Sender(), lambda: datetime.now(UTC))
    for job in mail_jobs(engine, accepted["id"]).values():
        worker.run(job)
    assert boss.overview().json()["broadcast"]["mail"]["accepted"] == 2
    # Два разных запроса на свободном слоте конкурируют из двух активных сессий.
    second_owner, _ = owner(engine, "parallel-owner@example.invalid")
    bodies = [
        payload(message, actor.post(PREVIEW, message).json()) for actor in (boss, second_owner)
    ]
    with ThreadPoolExecutor(max_workers=2) as pool:
        left = pool.submit(boss.post, CONFIRM, bodies[0])
        right = pool.submit(second_owner.post, CONFIRM, bodies[1])
        assert sorted([left.result().status_code, right.result().status_code]) == [200, 409]
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM admin_journal WHERE kind='broadcast'")) == 2


def mailpit_accepts(address: str, subject: str, *, body: str | None = None) -> bool:
    """Ограниченно дождаться индекса тестового приёмника после SMTP-принятия."""
    deadline = time.monotonic() + MAILPIT_INDEX_WAIT_SECONDS
    while True:
        if mailpit_contains(address, subject, body=body):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(MAILPIT_INDEX_POLL_SECONDS)


def mailpit_contains(address: str, subject: str, *, body: str | None = None) -> bool:
    """Проверить тему синтетического письма и при необходимости его простой текст."""
    response = httpx.get(
        MAILPIT_HTTP + "/api/v1/search",
        params={"query": f"to:{address}"},
        timeout=5,
    )
    response.raise_for_status()
    message = next(
        (item for item in response.json()["messages"] if item["Subject"] == subject), None
    )
    if message is None:
        return False
    if body is None:
        return True
    detail = httpx.get(f"{MAILPIT_HTTP}/api/v1/message/{message['ID']}", timeout=5)
    detail.raise_for_status()
    # SMTP использует CRLF и добавляет завершающий перевод строки.
    received: str = detail.json()["Text"]
    return received.replace("\r\n", "\n").removesuffix("\n") == body


def test_mailpit_assertion_waits_for_message_index(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    responses = [
        httpx.Response(200, json={"messages": []}, request=httpx.Request("GET", MAILPIT_HTTP)),
        httpx.Response(
            200,
            json={"messages": [{"Subject": "Synthetic indexed message", "ID": "fixture"}]},
            request=httpx.Request("GET", MAILPIT_HTTP),
        ),
    ]
    lookup = Mock(side_effect=responses)
    monkeypatch.setattr(httpx, "get", lookup)
    assert mailpit_accepts("fixture@example.invalid", "Synthetic indexed message")
    assert lookup.call_count == 2


def run_job(worker: Worker, identity: str) -> None:
    worker.run(UUID(identity))


def test_mailpit_and_terminal_results_survive_queue_cleanup(engine: Engine) -> None:
    browser, accepted_target = owner(engine, f"mailpit-{uuid4()}@example.invalid")
    failed_target = seed(engine, "failed@example.invalid")
    unknown_target = seed(engine, "unknown@example.invalid")
    changed_target = seed(engine, "changed@example.invalid")
    removed_target = seed(engine, "removed@example.invalid")
    expired_target = seed(engine, "expired@example.invalid")
    subject = f"Synthetic mail {uuid4()}"
    message = draft(subject=subject)
    data = payload(message, browser.post(PREVIEW, message).json())
    operation = browser.post(CONFIRM, data).json()["operation"]
    jobs = mail_jobs(engine, operation["id"])
    now = datetime.now(UTC)
    with engine.connect() as db:
        accepted_email = db.scalar(
            text("SELECT email FROM accounts WHERE id=:id"), {"id": accepted_target}
        )
    assert isinstance(accepted_email, str)
    change_address(engine, changed_target, "changed-later@example.invalid")
    change_address(engine, changed_target, "changed@example.invalid")
    with engine.begin() as db:
        db.execute(
            text("UPDATE accounts SET deleted_at=:now WHERE id=:id"),
            {"now": now, "id": removed_target},
        )
    temporary = Sender("temporary")
    unknown = Sender("unknown")
    failed = Sender("failed")
    skipped = Sender()
    Worker(engine, send, lambda: now).run(jobs[accepted_target])
    assert mailpit_accepts(accepted_email, subject)
    Worker(engine, temporary, lambda: now).run(jobs[unknown_target])
    Worker(engine, unknown, lambda: now).run(jobs[unknown_target])
    assert unknown.calls == 0
    retry_at = now + timedelta(seconds=RETRY_SECONDS)
    Worker(engine, unknown, lambda: retry_at).run(jobs[unknown_target])
    Worker(engine, unknown, lambda: retry_at).run(jobs[unknown_target])
    assert temporary.calls == unknown.calls == 1
    Worker(engine, failed, lambda: now).run(jobs[failed_target])
    for target in (changed_target, removed_target):
        Worker(engine, skipped, lambda: now).run(jobs[target])
    assert skipped.calls == 0
    assert expired_target in jobs
    cleanup(engine, now + timedelta(days=2))
    cleanup(engine, now + timedelta(days=2) + MAIL_CARD_TTL)
    result = browser.client.get(f"{API}/admin/mail/{operation['id']}").json()
    assert result["mail"] == {
        "total": 6,
        "pending": 0,
        "accepted": 1,
        "failed": 1,
        "unknown": 1,
        "skipped": 3,
    }
    assert browser.post(CONFIRM, data).json()["operation"] == result
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM mail_jobs")) == 0
        assert db.scalar(text("SELECT count(*) FROM mail_payloads")) == 0
    journal = browser.post("/admin/journal", {})
    for marker in (accepted_email, subject, "Synthetic private body"):
        assert marker not in journal.text
    cleanup(engine, now + JOURNAL_TTL + timedelta(seconds=1))
    assert browser.post("/admin/journal", {}).json()["entries"] == []


def test_dispatch_routes_administrative_mail_via_outbox(engine: Engine) -> None:
    browser, _ = owner(engine)
    address = f"dispatch-{uuid4()}@example.invalid"
    target = seed(engine, address)
    message = draft(target)
    prepared = browser.post(PREVIEW, message).json()
    operation = browser.post(CONFIRM, payload(message, prepared, single=True)).json()["operation"]
    now = datetime.now(UTC)
    dispatch(engine, partial(run_job, Worker(engine, send, lambda: now)), now)
    assert mailpit_accepts(address, str(message["subject"]))
    assert browser.client.get(f"{API}/admin/mail/{operation['id']}").json()["mail"]["accepted"] == 1


def test_broadcast_empty_audience_cannot_start(engine: Engine) -> None:
    from sqlalchemy.orm import Session

    from peakflow.admin.mail import confirm, preview
    from peakflow.contract.admin import AdminMailConfirm, AdminMailDraft
    from peakflow.db.queries import Queries
    from peakflow.errors import Rejected

    # В HTTP сам действующий администратор уже входит в аудиторию. Проверяем
    # защитный инвариант сценария независимо от текущего способа допуска.
    now, actor = datetime.now(UTC), uuid4()
    message = AdminMailDraft.model_validate(draft())
    empty = preview(actor, now, message, [])
    confirmation = AdminMailConfirm.model_validate(payload(draft(), empty))
    with Session(engine) as session, session.begin():
        q = Queries(session)
        with pytest.raises(Rejected, match="admin_no_recipients"):
            confirm(q, actor, now, confirmation)
        result = q.one("SELECT count(*) AS n FROM admin_journal")
        assert result is not None and result["n"] == 0


def test_dispatch_reserves_individual_delivery_while_broadcast_is_queued(engine: Engine) -> None:
    browser, identity = owner(engine)
    bulk = draft()
    pending = browser.post(CONFIRM, payload(bulk, browser.post(PREVIEW, bulk).json()))
    assert pending.status_code == 200
    single = draft(identity)
    accepted = browser.post(
        CONFIRM, payload(single, browser.post(PREVIEW, single).json(), single=True)
    )
    assert accepted.status_code == 200
    immediate: list[str] = []
    broadcast: list[str] = []
    dispatch(engine, immediate.append, datetime.now(UTC), publish_bulk=broadcast.append)
    assert immediate == [str(mail_jobs(engine, accepted.json()["operation"]["id"])[identity])]
    assert broadcast == [str(mail_jobs(engine, pending.json()["operation"]["id"])[identity])]


def test_redis_delivers_regular_mail_ahead_of_published_broadcast(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from peakflow.mail import tasks

    queue = "mail-priority-probe-" + uuid4().hex
    monkeypatch.setattr(tasks, "TASK_QUEUE", queue)
    bulk, immediate = str(uuid4()), str(uuid4())
    tasks.publish_broadcast(bulk)
    tasks.publish(immediate)
    with tasks.app.connection_for_read() as connection, connection.SimpleQueue(queue) as receiver:
        for identity in (immediate, bulk):
            received = receiver.get(block=True, timeout=5)
            assert received.payload[0] == [identity]
            received.ack()
