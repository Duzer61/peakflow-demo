"""Характеристики границ auth до переноса правил; только синтетическая PG-схема."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import Engine, event, text
from sqlalchemy.orm import Session
from test_auth import CONFIRMATION, NOW, PASSWORD, Browser, code, registered
from test_auth import engine as engine
from test_captcha_usage import ParallelValidation, UnlockedValidation, count, real_settings

from peakflow.auth.limits import CODE_MAIL_WINDOW, OTP_RESEND_DELAY, RECOVERY_GRANT_TTL
from peakflow.auth.passwords import password_hash, password_matches
from peakflow.auth.service import AuthService
from peakflow.config import LOCAL_HOST, LOCAL_ORIGIN
from peakflow.errors import Rejected
from peakflow.operations.models import OperationContext, Permit, ReceiptDetails
from peakflow.operations.repository import OperationRepository
from peakflow.operations.service import PERMIT_TTL
from peakflow.security.primitives import mac

pytestmark = [pytest.mark.integration, pytest.mark.allow_hosts([LOCAL_HOST])]
WAIT_FOR_QUERY_SECONDS = 5
CONCURRENT_RESULT_TIMEOUT_SECONDS = 2 * WAIT_FOR_QUERY_SECONDS


class PasswordWork:
    """Считать реальные Argon2-вызовы и проверять освобождение SQL locks."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.hashes = 0
        self.checks = 0
        self.now = NOW
        self.advance = timedelta()

    def unlocked(self) -> None:
        with self.engine.begin() as db:
            for table in ("rate_subjects", "browser_contexts", "accounts", "sessions"):
                db.execute(text(f"SELECT * FROM {table} FOR UPDATE NOWAIT"))

    def hash(self, value: str) -> str:
        self.unlocked()
        self.hashes += 1
        result = password_hash(value)
        self.now += self.advance
        return result

    def verify(self, encoded: str, value: str) -> bool:
        self.unlocked()
        self.checks += 1
        return password_matches(encoded, value)


def watch_passwords(monkeypatch: pytest.MonkeyPatch, work: PasswordWork) -> None:
    monkeypatch.setattr("peakflow.auth.password_attempts.password_hash", work.hash)
    monkeypatch.setattr("peakflow.auth.password_attempts.password_matches", work.verify)


def invoke(
    browser: Browser, action: str, data: dict[str, Any], target: str | None = None
) -> tuple[dict[str, Any], dict[str, str]]:
    return browser.service.handle(
        action,
        data,
        target,
        browser.cookies,
        browser.csrf,
        LOCAL_ORIGIN,
        LOCAL_HOST,
        browser.now,
    )


def password_events(engine: Engine) -> int:
    with engine.connect() as db:
        return int(
            db.scalar(text("SELECT count(*) FROM rate_events WHERE action='password_check'"))
        )


def recovery_grant(browser: Browser, engine: Engine) -> str:
    browser.now += OTP_RESEND_DELAY + timedelta(seconds=1)
    flow = browser.mutate(
        "recovery",
        "flow_start",
        {
            "email": "person@example.invalid",
            "tab_id": browser.tab,
            "captcha": {"token": "local-success"},
        },
    )
    browser.mutate(
        "verify",
        "flow_verify",
        {
            "recipient": "primary",
            "code": code(engine, flow["id"]),
        },
        flow["id"],
    )
    return str(flow["id"])


@pytest.mark.parametrize("failure", ["browser", "csrf", "permit"])
@pytest.mark.parametrize("action", ["login", "registration"])
def test_admission_rejects_before_password_or_provider(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
    action: str,
) -> None:
    b = Browser(AuthService(engine, settings=real_settings()))
    b.call("session")
    permit = b.call(
        "permit", {"kind": "login" if action == "login" else "flow_start", "target_id": None}
    )
    data = {
        "operation": permit,
        "email": "person@example.invalid",
        "password": PASSWORD,
        "name": None,
        "tab_id": b.tab,
        "confirmation": CONFIRMATION,
        "captcha": {"token": "synthetic-admission"},
    }
    if failure == "browser":
        b.cookies = {}
    elif failure == "csrf":
        b.csrf = "synthetic-invalid"
    else:
        data["operation"] = {}
    work, provider = PasswordWork(engine), UnlockedValidation(engine)
    watch_passwords(monkeypatch, work)
    monkeypatch.setattr("peakflow.auth.captcha.build_opener", lambda *args: provider)
    with pytest.raises(Rejected):
        invoke(b, action, data)
    assert (work.hashes, work.checks, provider.calls, count(engine), password_events(engine)) == (
        0,
        0,
        0,
        0,
        0,
    )


@pytest.mark.parametrize("action", ["registration", "passwordChange", "recoveryComplete"])
def test_replay_has_no_password_work_budget_or_cookies(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
) -> None:
    target = None
    if action == "registration":
        b = Browser(AuthService(engine))
        b.call("session")
        kind = "flow_start"
        data = {
            "email": "person@example.invalid",
            "password": PASSWORD,
            "name": None,
            "tab_id": b.tab,
            "confirmation": CONFIRMATION,
            "captcha": {"token": "local-success"},
        }
    else:
        b, _ = registered(engine)
        if action == "passwordChange":
            kind = "password_change"
            data = {"current_password": PASSWORD, "new_password": "Synthetic changed phrase 2026"}
        else:
            target, kind = recovery_grant(b, engine), "flow_complete"
            data = {"new_password": "Synthetic recovered phrase 2026"}
    data["operation"] = b.call("permit", {"kind": kind, "target_id": target})
    work = PasswordWork(engine)
    watch_passwords(monkeypatch, work)
    result, cookies = invoke(b, action, data, target)
    b.cookies.update(cookies)
    before = work.hashes, work.checks, password_events(engine)
    replay, cookies = invoke(b, action, {**data, "captcha": {"token": "local-denied"}}, target)
    assert replay == result
    assert cookies == {}
    assert before == (work.hashes, work.checks, password_events(engine))
    assert work.hashes == 1
    assert work.checks == (1 if action == "passwordChange" else 0)


def fail_receipt(
    repo: OperationRepository, ctx: OperationContext, permit: Permit, details: ReceiptDetails
) -> None:
    """Отказать после security-change/notice, оставляя rollback координатору."""
    notices = repo.queries.one("SELECT count(*) AS n FROM mail_jobs WHERE kind='security_notice'")
    assert notices is not None and notices["n"] > 0
    raise RuntimeError("synthetic receipt failure")


def security_snapshot(engine: Engine) -> list[list[tuple[Any, ...]]]:
    # Область содержит только строки этой одноразовой синтетической схемы.
    with engine.connect() as db:
        return [
            list(db.execute(text(f"SELECT * FROM {table} ORDER BY 1,2")))
            for table in (
                "accounts",
                "sessions",
                "auth_flows",
                "auth_codes",
                "mail_jobs",
                "mail_payloads",
                "outbox",
                "operation_receipts",
            )
        ]


def test_receipt_failure_rolls_back_security_change_but_not_password_reservation(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    b, _ = registered(engine)
    # До receipt уже изменены credentials/session/notice; откатить нужно
    # весь эффект, сохранив только IP-резерв из отдельной P.
    data = {
        "operation": b.call("permit", {"kind": "password_change", "target_id": None}),
        "current_password": PASSWORD,
        "new_password": "Synthetic rollback phrase 2026",
    }
    snapshot = security_snapshot(engine)
    monkeypatch.setattr(OperationRepository, "save", fail_receipt)
    with pytest.raises(RuntimeError, match="synthetic receipt failure"):
        invoke(b, "passwordChange", data)
    assert security_snapshot(engine) == snapshot
    assert password_events(engine) == 1


def reject_receipt(
    repo: OperationRepository, ctx: OperationContext, permit: Permit, details: ReceiptDetails
) -> None:
    raise RuntimeError("synthetic receipt failure")


def test_captcha_and_password_commits_survive_final_receipt_failure(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registered(engine)
    b = Browser(AuthService(engine, settings=real_settings()))
    b.call("session")
    provider = UnlockedValidation(engine)
    monkeypatch.setattr("peakflow.auth.captcha.build_opener", lambda *args: provider)
    monkeypatch.setattr(OperationRepository, "save", reject_receipt)
    with pytest.raises(RuntimeError, match="synthetic receipt failure"):
        b.mutate(
            "login",
            "login",
            {
                "email": "person@example.invalid",
                "password": PASSWORD,
                "captcha": {"token": "synthetic-rollback"},
            },
        )
    assert password_events(engine) == count(engine) == provider.calls == 1
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM sessions")) == 1
        assert db.scalar(text("SELECT count(*) FROM operation_receipts WHERE kind='login'")) == 0


def test_dummy_verification_consumes_ip_budget_and_persists_failure_without_receipt(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    b = Browser(AuthService(engine))
    b.call("session")
    work = PasswordWork(engine)
    watch_passwords(monkeypatch, work)
    with pytest.raises(Rejected, match="credentials_invalid") as failure:
        b.mutate(
            "login",
            "login",
            {
                "email": "absent@example.invalid",
                "password": PASSWORD,
                "captcha": {"token": "local-success"},
            },
        )
    assert failure.value.persist
    assert work.checks == password_events(engine) == 1
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM sessions")) == 0
        assert db.scalar(text("SELECT count(*) FROM operation_receipts")) == 0
        assert (
            db.scalar(
                text("SELECT password_failures FROM rate_subjects WHERE subject_hash=:key"),
                {"key": mac("subject", "address:absent@example.invalid")},
            )
            == 1
        )


class CommitReplyLost:
    """Сымитировать потерю подтверждения уже состоявшегося финального commit."""

    def __init__(self, operation: str) -> None:
        self.operation = operation
        self.final = False
        self.commits = 0

    def before(self, session: Session) -> None:
        self.final = bool(
            session.scalar(
                text("SELECT count(*) FROM operation_receipts WHERE operation_id=:id"),
                {"id": self.operation},
            )
        )

    def after(self, session: Session) -> None:
        self.commits += 1
        if self.final:
            raise RuntimeError("synthetic commit reply lost")


def test_unknown_commit_does_not_retry_or_issue_another_session(engine: Engine) -> None:
    b, _ = registered(engine)
    permit = b.call("permit", {"kind": "password_change", "target_id": None})
    data = {
        "operation": permit,
        "current_password": PASSWORD,
        "new_password": "Synthetic committed phrase 2026",
    }
    lost = CommitReplyLost(permit["operation_id"])
    event.listen(Session, "before_commit", lost.before)
    event.listen(Session, "after_commit", lost.after)
    try:
        with pytest.raises(RuntimeError, match="synthetic commit reply lost"):
            invoke(b, "passwordChange", data)
    finally:
        event.remove(Session, "before_commit", lost.before)
        event.remove(Session, "after_commit", lost.after)
    assert lost.commits == 2  # P и F, без повторного выполнения после неизвестного исхода.
    result, cookies = invoke(b, "passwordChange", data)
    assert result["state"] == "committed" and cookies == {}
    with engine.connect() as db:
        assert db.scalar(text("SELECT security_revision FROM accounts")) == 2
        assert db.scalar(text("SELECT count(*) FROM sessions")) == 2
        assert db.scalar(text("SELECT count(*) FROM mail_jobs WHERE kind='security_notice'")) == 1


@pytest.mark.parametrize("expired", ["grant", "permit"])
def test_fresh_clock_rejects_expired_recovery_authority_after_hash(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    expired: str,
) -> None:
    b, _ = registered(engine)
    target = recovery_grant(b, engine)
    data = {
        "operation": b.call("permit", {"kind": "flow_complete", "target_id": target}),
        "new_password": "Synthetic late recovery phrase 2026",
    }
    work = PasswordWork(engine)
    work.now, work.advance = b.now, (RECOVERY_GRANT_TTL if expired == "grant" else PERMIT_TTL)
    b.service.clock = lambda: work.now
    watch_passwords(monkeypatch, work)
    snapshot = security_snapshot(engine)
    with pytest.raises(
        Rejected, match="flow_expired" if expired == "grant" else "operation_expired"
    ):
        invoke(b, "recoveryComplete", data, target)
    assert work.hashes == 1
    assert security_snapshot(engine) == snapshot


def test_registration_address_preserves_pending_values_and_replaces_code_atomically(
    engine: Engine,
) -> None:
    b = Browser(AuthService(engine))
    b.call("session")
    flow = b.start()
    with engine.connect() as db:
        pending = db.execute(
            text("SELECT pending_password_hash,pending_name,expires_at,tab_id FROM auth_flows")
        ).one()
    with pytest.raises(Rejected, match="rate_limited"):
        b.mutate(
            "registrationAddress",
            "flow_address_change",
            {
                "new_email": "corrected@example.invalid",
                "captcha": {"token": "local-success"},
            },
            flow["id"],
        )
    b.now += OTP_RESEND_DELAY + timedelta(seconds=1)
    result = b.mutate(
        "registrationAddress",
        "flow_address_change",
        {
            "new_email": "corrected@example.invalid",
            "captcha": {"token": "local-success"},
        },
        flow["id"],
    )
    assert result["email"] == "corrected@example.invalid"
    with engine.connect() as db:
        assert (
            db.execute(
                text("SELECT pending_password_hash,pending_name,expires_at,tab_id FROM auth_flows")
            ).one()
            == pending
        )
        assert db.scalar(text("SELECT generation FROM auth_codes")) == 2
        assert db.execute(
            text("SELECT state FROM mail_jobs ORDER BY code_generation")
        ).scalars().all() == ["cancelled", "queued"]
        assert (
            db.scalar(
                text(
                    "SELECT count(*) FROM rate_events "
                    "WHERE action='code_mail' AND subject_hash=:key"
                ),
                {"key": mac("subject", "address:corrected@example.invalid")},
            )
            == 1
        )
    b.mutate(
        "verify",
        "flow_verify",
        {"recipient": "primary", "code": code(engine, flow["id"])},
        flow["id"],
    )
    assert b.call("account")["email"] == "corrected@example.invalid"
    with pytest.raises(Rejected, match="flow_state_changed"):
        b.mutate(
            "registrationAddress",
            "flow_address_change",
            {
                "new_email": "later@example.invalid",
                "captcha": {"token": "local-success"},
            },
            flow["id"],
        )


def test_registration_address_rejects_wrong_purpose_and_resend_confirmed_side(
    engine: Engine,
) -> None:
    b, _ = registered(engine)
    b.now += OTP_RESEND_DELAY + timedelta(seconds=1)
    flow = b.mutate(
        "emailChange",
        "flow_start",
        {
            "new_email": "changed@example.invalid",
            "tab_id": b.tab,
            "current_password": PASSWORD,
            "captcha": {"token": "local-success"},
        },
    )
    snapshot = security_snapshot(engine)
    with pytest.raises(Rejected, match="flow_state_changed"):
        b.mutate(
            "registrationAddress",
            "flow_address_change",
            {
                "new_email": "later@example.invalid",
                "captcha": {"token": "local-success"},
            },
            flow["id"],
        )
    assert security_snapshot(engine) == snapshot
    b.mutate(
        "verify",
        "flow_verify",
        {"recipient": "old", "code": code(engine, flow["id"], "old")},
        flow["id"],
    )
    b.now += OTP_RESEND_DELAY + timedelta(seconds=1)
    snapshot = security_snapshot(engine)
    with pytest.raises(Rejected, match="flow_state_changed"):
        b.mutate(
            "resend",
            "flow_resend",
            {"recipient": "old", "captcha": {"token": "local-success"}},
            flow["id"],
        )
    assert security_snapshot(engine) == snapshot


def concurrent_call(
    browser: Browser, data: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, str]]:
    return invoke(browser, "login", data)


def test_same_permit_can_validate_twice_but_commits_one_effect(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registered(engine)
    b = Browser(AuthService(engine, settings=real_settings()))
    b.call("session")
    provider = ParallelValidation()
    monkeypatch.setattr("peakflow.auth.captcha.build_opener", lambda *args: provider)
    data = {
        "operation": b.call("permit", {"kind": "login", "target_id": None}),
        "email": "person@example.invalid",
        "password": PASSWORD,
        "captcha": {"token": "synthetic-concurrent-permit"},
    }
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(concurrent_call, b, data) for _ in range(2)]
        results = [future.result(timeout=CONCURRENT_RESULT_TIMEOUT_SECONDS) for future in futures]
    assert sorted(result["authenticated"] for result, _ in results) == [False, True]
    assert sorted(bool(cookies) for _, cookies in results) == [False, True]
    assert count(engine) == 2
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM sessions")) == 2
        assert db.scalar(text("SELECT count(*) FROM operation_receipts WHERE kind='login'")) == 1


class TimedValidation(UnlockedValidation):
    """Сдвинуть контролируемые часы непосредственно во внешней проверке."""

    def __init__(self, engine: Engine, work: PasswordWork) -> None:
        super().__init__(engine)
        self.work = work

    def open(self, request: Any, timeout: int) -> Any:
        self.work.unlocked()
        response = super().open(request, timeout)
        self.work.now += PERMIT_TTL
        return response


def test_successful_provider_is_counted_even_if_permit_expires_during_https(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    work = PasswordWork(engine)
    b = Browser(AuthService(engine, settings=real_settings(), clock=lambda: work.now))
    b.call("session")
    provider = TimedValidation(engine, work)
    monkeypatch.setattr("peakflow.auth.captcha.build_opener", lambda *args: provider)
    watch_passwords(monkeypatch, work)
    with pytest.raises(Rejected, match="operation_expired"):
        b.mutate(
            "registration",
            "flow_start",
            {
                "email": "person@example.invalid",
                "password": PASSWORD,
                "name": None,
                "tab_id": b.tab,
                "confirmation": CONFIRMATION,
                "captcha": {"token": "synthetic-expiring-permit"},
            },
        )
    assert count(engine) == provider.calls == 1
    assert work.hashes == work.checks == password_events(engine) == 0
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM auth_flows")) == 0


def test_operator_exception_is_rechecked_after_password_work(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    work = PasswordWork(engine)
    b = Browser(AuthService(engine, settings=real_settings(), clock=lambda: work.now))
    b.call("session")
    with engine.begin() as db:
        db.execute(
            text("UPDATE service_control SET captcha_disabled_until=:until"),
            {"until": NOW + OTP_RESEND_DELAY},
        )
    work.advance = OTP_RESEND_DELAY
    watch_passwords(monkeypatch, work)
    provider = UnlockedValidation(engine)
    monkeypatch.setattr("peakflow.auth.captcha.build_opener", lambda *args: provider)
    with pytest.raises(Rejected, match="captcha_rejected"):
        b.start()
    assert work.hashes == 1
    assert provider.calls == count(engine) == 0
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM auth_flows")) == 0


class DeleteAfterPassword(PasswordWork):
    """Отметить владельца удалённым после успешного Argon2, вне auth locks."""

    def verify(self, encoded: str, value: str) -> bool:
        result = super().verify(encoded, value)
        with self.engine.begin() as db:
            db.execute(text("UPDATE accounts SET deleted_at=:now"), {"now": NOW})
        return result


@pytest.mark.parametrize("action", ["login", "passwordChange", "accountDelete"])
def test_deleted_owner_during_password_work_cannot_apply_effect(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
) -> None:
    owner, _ = registered(engine)
    b = owner
    if action == "login":
        b = Browser(owner.service)
        b.call("session")
    work = DeleteAfterPassword(engine)
    watch_passwords(monkeypatch, work)
    data = (
        {
            "email": "person@example.invalid",
            "password": PASSWORD,
            "captcha": {"token": "local-success"},
        }
        if action == "login"
        else {"current_password": PASSWORD, "new_password": "Synthetic deleted owner phrase 2026"}
    )
    kind = {
        "login": "login",
        "passwordChange": "password_change",
        "accountDelete": "account_delete",
    }[action]
    with pytest.raises(
        Rejected, match="credentials_invalid" if action == "login" else "authentication_required"
    ):
        b.mutate(action, kind, data)
    assert work.checks == password_events(engine) == 1
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM sessions")) == 1
        assert (
            db.scalar(
                text("SELECT count(*) FROM operation_receipts WHERE kind=:kind"), {"kind": kind}
            )
            == 0
        )


def test_registration_address_budget_failure_rolls_back_address_code_and_mail(
    engine: Engine,
) -> None:
    b = Browser(AuthService(engine))
    b.call("session")
    flow = b.start()
    b.now += OTP_RESEND_DELAY + timedelta(seconds=1)
    # Независимые tabs уже израсходовали адресное окно новым адресом.
    for _ in range(CODE_MAIL_WINDOW["address"][0]):
        other = Browser(b.service)
        other.call("session")
        other.start("busy-budget@example.invalid")
    snapshot = security_snapshot(engine)
    with pytest.raises(Rejected, match="rate_limited"):
        b.mutate(
            "registrationAddress",
            "flow_address_change",
            {
                "new_email": "busy-budget@example.invalid",
                "captcha": {"token": "local-success"},
            },
            flow["id"],
        )
    assert security_snapshot(engine) == snapshot


class WaitingBrowser:
    """Отметить начало блокирующего SELECT без чтения SQL-параметров."""

    def __init__(self) -> None:
        from threading import Event

        self.entered = Event()

    def before(
        self,
        connection: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        many: bool,
    ) -> None:
        if statement.startswith("SELECT * FROM browser_contexts WHERE token_hash"):
            self.entered.set()


def test_admission_refreshes_time_after_waiting_for_browser_lock(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    work = PasswordWork(engine)
    b = Browser(AuthService(engine, clock=lambda: work.now))
    b.call("session")
    data = {
        "operation": b.call("permit", {"kind": "flow_start", "target_id": None}),
        "email": "person@example.invalid",
        "password": PASSWORD,
        "name": None,
        "tab_id": b.tab,
        "confirmation": CONFIRMATION,
        "captcha": {"token": "local-success"},
    }
    waiting = WaitingBrowser()
    watch_passwords(monkeypatch, work)
    event.listen(engine, "before_cursor_execute", waiting.before)
    try:
        with ThreadPoolExecutor(1) as pool:
            with engine.begin() as db:
                db.execute(text("SELECT id FROM browser_contexts FOR UPDATE"))
                future = pool.submit(invoke, b, "registration", data)
                assert waiting.entered.wait(timeout=WAIT_FOR_QUERY_SECONDS)
                # Даже начавшаяся до срока транзакция обязана обновить clock
                # после получения browser lock; исходный now остаётся прежним.
                work.now += PERMIT_TTL
            with pytest.raises(Rejected, match="operation_expired"):
                future.result(timeout=WAIT_FOR_QUERY_SECONDS)
    finally:
        event.remove(engine, "before_cursor_execute", waiting.before)
    assert work.hashes == work.checks == password_events(engine) == 0
