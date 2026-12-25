from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text

from peakflow.auth.limits import CODE_MAIL_WINDOW, OTP_RESEND_DELAY
from peakflow.auth.registration import DOCUMENT_VERSIONS
from peakflow.auth.service import AuthService
from peakflow.config import POSTGRES_LOCK_TIMEOUT_MS, Settings
from peakflow.diary.service import ACTIONS as DIARY_ACTIONS
from peakflow.diary.service import DiaryService
from peakflow.errors import Rejected
from peakflow.operations.entrypoints import OperationService
from peakflow.operations.models import ACCOUNT_BOUND_KINDS
from peakflow.security.encryption import decrypt

pytestmark = [pytest.mark.integration, pytest.mark.allow_hosts(["127.0.0.1"])]
NOW = datetime(2026, 10, 29, 12, tzinfo=UTC)
PASSWORD = "Synthetic phrase for tests 2026"
SHORT_REPEATED_PASSWORD = ("😀🙃éÉ" * 4)[:15]


CONFIRMATION = {"terms_accepted": True, "data_consent_given": True, **DOCUMENT_VERSIONS}


@pytest.fixture
def engine() -> Iterator[Engine]:
    root = create_engine(Settings("test").database_url, hide_parameters=True)
    schema = "auth_" + uuid4().hex
    with root.begin() as db:
        db.execute(text(f'CREATE SCHEMA "{schema}"'))
        db.execute(text(f'SET LOCAL search_path TO "{schema}"'))
        config = Config(str(Path(__file__).parents[2] / "alembic.ini"))
        config.attributes["connection"] = db
        command.upgrade(config, "head")
    isolated = create_engine(
        Settings("test").database_url,
        hide_parameters=True,
        connect_args={"options": f"-csearch_path={schema}"},
    )
    yield isolated
    isolated.dispose()
    with root.begin() as db:
        db.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
    root.dispose()


class Browser:
    def __init__(self, service: AuthService) -> None:
        self.service = service
        self.cookies: dict[str, str] = {}
        self.now = NOW
        self.csrf = ""
        self.tab = str(uuid4())

    def call(
        self, action: str, data: dict[str, Any] | None = None, target: str | None = None
    ) -> dict[str, Any]:
        service: AuthService | DiaryService | OperationService = self.service
        if action in DIARY_ACTIONS:
            service = DiaryService(self.service.engine, clock=self.service.clock)
        elif action in {"permit", "operation"}:
            service = OperationService(self.service.engine, clock=self.service.clock)
        result, cookies = service.handle(
            action,
            data or {},
            target,
            self.cookies,
            self.csrf,
            "http://127.0.0.1:5173",
            "127.0.0.1",
            self.now,
        )
        self.cookies.update(cookies)
        if "csrf_token" in result:
            self.csrf = result["csrf_token"]
        return result

    def mutate(
        self, action: str, kind: str, data: dict[str, Any] | None = None, target: str | None = None
    ) -> dict[str, Any]:
        permit = self.permit(kind, target)
        return self.call(action, {**(data or {}), "operation": permit}, target)

    def permit(self, kind: str, target: str | None = None) -> dict[str, Any]:
        """Запросить разрешение от аккаунта, подтверждённого обычной пробой сессии."""
        body: dict[str, Any] = {"kind": kind, "target_id": target}
        if kind in ACCOUNT_BOUND_KINDS:
            profile = self.call("session")["profile"]
            if profile is not None:
                body["expected_account_id"] = profile["id"]
        return self.call("permit", body)

    def registration_data(self, email: str = "person@example.invalid") -> dict[str, Any]:
        return {
            "email": email,
            "password": PASSWORD,
            "name": None,
            "tab_id": self.tab,
            "captcha": {"token": "local-success"},
            "confirmation": CONFIRMATION.copy(),
        }

    def start(self, email: str = "person@example.invalid") -> dict[str, Any]:
        return self.mutate("registration", "flow_start", self.registration_data(email))


def code(engine: Engine, flow: str, recipient: str = "primary") -> str:
    with engine.connect() as db:
        row = db.execute(
            text(
                "SELECT p.ciphertext, m.id FROM mail_jobs m JOIN mail_payloads p ON p.job_id=m.id "
                "WHERE flow_id=:flow AND recipient=:recipient ORDER BY event_at DESC, "
                "code_generation DESC LIMIT 1"
            ),
            {"flow": flow, "recipient": recipient},
        ).one()
        result: str = decrypt(bytes(row[0]), str(row[1]))["code"]
        return result


def registered(engine: Engine, *, now: datetime = NOW) -> tuple[Browser, str]:
    """Создать аккаунт и сессию на времени сценария с первого запроса."""
    b = Browser(AuthService(engine))
    b.now = now
    b.call("session")
    flow = b.start()
    b.mutate(
        "verify",
        "flow_verify",
        {"recipient": "primary", "code": code(engine, flow["id"])},
        flow["id"],
    )
    return b, flow["id"]


def test_registration_is_bound_to_pending_password_and_receipt(engine: Engine) -> None:
    anonymous = Browser(AuthService(engine))
    anonymous.call("session")
    data = {**anonymous.registration_data(), "password": SHORT_REPEATED_PASSWORD}
    with pytest.raises(Rejected, match="^password_distinct_characters$"):
        anonymous.mutate("registration", "flow_start", data)

    b, flow = registered(engine)
    state = b.call("session")
    assert state["authenticated"] is True
    assert state["profile"]["email"] == "person@example.invalid"
    assert b.call("flow", target=flow)["step"] == "completed"
    other = Browser(b.service)
    other.call("session")
    with pytest.raises(Rejected, match="resource_not_found"):
        other.call("flow", target=flow)
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM accounts")) == 1
        assert db.scalar(text("SELECT pending_password_hash FROM auth_flows")) is None
        assert db.scalar(text("SELECT count(*) FROM auth_codes")) == 0


def test_closed_registration_blocks_pending_flow_until_reopened(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Отклонить старт, код, переотправку и смену адреса без побочных эффектов."""
    monkeypatch.setenv("PEAKFLOW_RUNTIME", "test")
    monkeypatch.setenv("PEAKFLOW_REGISTRATION_ENABLED", "1")
    open_service = AuthService(engine)
    browser = Browser(open_service)
    browser.call("session")
    flow_id = browser.start()["id"]
    original_code = code(engine, flow_id)
    browser.now += OTP_RESEND_DELAY

    monkeypatch.setenv("PEAKFLOW_REGISTRATION_ENABLED", "0")
    browser.service = AuthService(engine)
    other = Browser(browser.service)
    other.call("session")
    with pytest.raises(Rejected, match="registration_closed"):
        other.start("another@example.invalid")
    for action, kind, body in (
        ("verify", "flow_verify", {"recipient": "primary", "code": original_code}),
        ("resend", "flow_resend", {"recipient": "primary", "captcha": {"token": "local-success"}}),
        (
            "registrationAddress",
            "flow_address_change",
            {"email": "changed@example.invalid", "captcha": {"token": "local-success"}},
        ),
    ):
        with pytest.raises(Rejected, match="registration_closed"):
            browser.mutate(action, kind, body, flow_id)
    assert code(engine, flow_id) == original_code
    assert browser.call("flow", target=flow_id)["email"] == "person@example.invalid"
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM accounts")) == 0
        for table in ("auth_flows", "auth_codes", "mail_jobs", "outbox"):
            assert db.scalar(text(f"SELECT count(*) FROM {table}")) == 1

    browser.service = open_service
    browser.mutate(
        "verify", "flow_verify", {"recipient": "primary", "code": original_code}, flow_id
    )
    assert browser.call("session")["authenticated"] is True


@pytest.mark.parametrize(
    ("confirmation", "error"),
    [
        (None, "registration_confirmation_required"),
        ({**CONFIRMATION, "terms_accepted": False}, "registration_confirmation_required"),
        ({**CONFIRMATION, "data_consent_given": False}, "registration_confirmation_required"),
        ({**CONFIRMATION, "terms_version": "outdated"}, "registration_documents_changed"),
        ({**CONFIRMATION, "privacy_version": "outdated"}, "registration_documents_changed"),
        ({**CONFIRMATION, "consent_version": "outdated"}, "registration_documents_changed"),
    ],
)
def test_registration_requires_both_confirmations_and_all_current_versions(
    engine: Engine, confirmation: dict[str, Any] | None, error: str
) -> None:
    """Отклонённая форма не создаёт заявку и не ставит письмо в очередь."""
    b = Browser(AuthService(engine))
    b.call("session")
    data = b.registration_data()
    if confirmation is None:
        del data["confirmation"]
    else:
        data["confirmation"] = confirmation
    with pytest.raises(Rejected, match=error):
        b.mutate("registration", "flow_start", data)
    with engine.connect() as db:
        for table in ("accounts", "auth_flows", "mail_jobs"):
            assert db.scalar(text(f"SELECT count(*) FROM {table}")) == 0


def test_registration_saves_confirmation_once_at_account_creation(engine: Engine) -> None:
    """Повтор обоих запросов сохраняет исходные версии и момент отметки."""
    b = Browser(AuthService(engine))
    b.call("session")
    start = {
        **b.registration_data(),
        "operation": b.call("permit", {"kind": "flow_start", "target_id": None}),
    }
    flow = b.call("registration", start)["id"]
    assert b.call("registration", start)["id"] == flow
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM accounts")) == 0
        assert db.scalar(text("SELECT count(*) FROM mail_jobs")) == 1
    b.now += timedelta(seconds=10)
    verify = {
        "recipient": "primary",
        "code": code(engine, flow),
        "operation": b.call("permit", {"kind": "flow_verify", "target_id": flow}),
    }
    assert b.call("verify", verify, flow)["step"] == "completed"
    assert b.call("verify", verify, flow)["step"] == "completed"
    with engine.connect() as db:
        account = db.execute(text("SELECT * FROM accounts")).mappings().one()
        assert all(account[key] == value for key, value in DOCUMENT_VERSIONS.items())
        assert account["registration_accepted_at"] == NOW
        assert account["created_at"] == b.now


def test_existing_account_can_login_without_registration_confirmation(engine: Engine) -> None:
    """Старому аккаунту доступен обычный вход при закрытой регистрации."""
    current, _ = registered(engine)
    legacy_email = "legacy@example.invalid"
    with engine.begin() as db:
        db.execute(
            text(
                "INSERT INTO accounts (id,email,email_key,password_hash,created_at) "
                "SELECT :id,:email,:email,password_hash,created_at FROM accounts"
            ),
            {"id": uuid4(), "email": legacy_email},
        )
    legacy = Browser(
        AuthService(engine, settings=replace(current.service.settings, registration_enabled=False))
    )
    legacy.call("session")
    state = legacy.mutate(
        "login",
        "login",
        {"email": legacy_email, "password": PASSWORD, "captcha": {"token": "local-success"}},
    )
    assert state["authenticated"] is True
    assert state["profile"]["email"] == legacy_email


@pytest.mark.parametrize("version", [None, "outdated"])
def test_pending_registration_without_current_confirmation_requires_restart(
    engine: Engine, version: str | None
) -> None:
    """Старый код не создаёт аккаунт после обновления документов или схемы."""
    b = Browser(AuthService(engine))
    b.call("session")
    flow = b.start()["id"]
    otp = code(engine, flow)
    with engine.begin() as db:
        db.execute(
            text(
                "UPDATE auth_flows SET terms_version=:version, privacy_version=:version, "
                "consent_version=:version"
            ),
            {"version": version},
        )
    with pytest.raises(Rejected, match="flow_expired"):
        b.mutate("verify", "flow_verify", {"recipient": "primary", "code": otp}, flow)
    assert b.call("flow", target=flow)["step"] == "expired"
    assert b.start()["id"] != flow
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM accounts")) == 0


@pytest.mark.parametrize("action", ["start", "resend", "change_address"])
def test_registration_on_taken_address_has_code_step_without_mail(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    """Занятый адрес сохраняет шаг кода, но не получает ни письмо, ни рабочий код."""
    b = Browser(AuthService(engine))
    b.call("session")
    flow = b.start() if action == "resend" else None
    registered(engine)
    synthetic_otp = 123456
    monkeypatch.setattr("peakflow.auth.flows.secrets.randbelow", lambda _limit: synthetic_otp)
    occupied = "PERSON@EXAMPLE.INVALID"
    captcha = {"token": "local-success"}
    if action == "start":
        flow = b.start(occupied)
    elif action == "resend":
        assert flow is not None
        b.now += OTP_RESEND_DELAY
        flow = b.mutate(
            "resend", "flow_resend", {"recipient": "primary", "captcha": captcha}, flow["id"]
        )
    else:
        flow = b.start("correctable@example.invalid")
        b.now += OTP_RESEND_DELAY
        flow = b.mutate(
            "registrationAddress",
            "flow_address_change",
            {"new_email": occupied, "captcha": captcha},
            flow["id"],
        )
    assert flow["step"] == "code"
    assert flow["codes"]["primary"]["resend_at"]
    with engine.connect() as db:
        assert db.scalar(
            text("SELECT count(*) FROM mail_jobs WHERE flow_id=:id"), {"id": flow["id"]}
        ) == (0 if action == "start" else 1)
        for table, job_column in (("mail_payloads", "job_id"), ("outbox", "mail_id")):
            assert (
                db.scalar(
                    text(
                        f"SELECT count(*) FROM {table} item JOIN mail_jobs job "
                        f"ON job.id=item.{job_column} WHERE job.flow_id=:id AND job.state='queued'"
                    ),
                    {"id": flow["id"]},
                )
                == 0
            )
    with pytest.raises(Rejected, match="code_invalid"):
        b.mutate(
            "verify",
            "flow_verify",
            {"recipient": "primary", "code": str(synthetic_otp)},
            flow["id"],
        )


def test_code_failure_is_committed_and_expired_code_cannot_be_used(engine: Engine) -> None:
    b = Browser(AuthService(engine))
    b.call("session")
    flow = b.start()
    otp = code(engine, flow["id"])
    wrong = "999999" if otp != "999999" else "000000"
    for _ in range(3):
        with pytest.raises(Rejected, match="code_invalid"):
            b.mutate("verify", "flow_verify", {"recipient": "primary", "code": wrong}, flow["id"])
    with pytest.raises(Rejected, match="code_expired"):
        b.mutate("verify", "flow_verify", {"recipient": "primary", "code": otp}, flow["id"])
    assert b.call("session")["authenticated"] is False


def test_password_change_revokes_previous_session_without_replaying_cookie(engine: Engine) -> None:
    b, _ = registered(engine)
    old = dict(b.cookies)
    permit = b.permit("password_change")
    data = {
        "operation": permit,
        "current_password": PASSWORD,
        "new_password": "Another synthetic phrase 2026",
    }
    with pytest.raises(Rejected, match="^password_distinct_characters$"):
        b.call("passwordChange", {**data, "new_password": SHORT_REPEATED_PASSWORD})
    result = b.call("passwordChange", data)
    fresh = dict(b.cookies)
    assert result["state"] == "committed"
    b.call("passwordChange", data)
    assert b.cookies == fresh
    b.cookies = old
    assert b.call("session")["authenticated"] is False
    with pytest.raises(Rejected, match="authentication_required"):
        b.call("account")


def test_unknown_recovery_has_same_public_shape_and_no_mail(engine: Engine) -> None:
    b = Browser(AuthService(engine))
    b.call("session")
    flow = b.mutate(
        "recovery",
        "flow_start",
        {"email": "absent@example.invalid", "tab_id": b.tab, "captcha": {"token": "local-success"}},
    )
    assert flow["step"] == "code"
    assert flow["codes"]["primary"] is not None
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM mail_jobs")) == 0
    b.now += timedelta(minutes=11)
    with pytest.raises(Rejected, match="flow_expired"):
        b.mutate("verify", "flow_verify", {"recipient": "primary", "code": "000000"}, flow["id"])


def test_permit_expires_even_after_receipt_cleanup_and_captcha_is_fail_closed(
    engine: Engine,
) -> None:
    b = Browser(AuthService(engine))
    b.call("session")
    permit = b.call("permit", {"kind": "flow_start", "target_id": None})
    b.now += timedelta(hours=1, seconds=1)
    with pytest.raises(Rejected, match="operation_expired"):
        b.call("registration", {"operation": permit})
    with pytest.raises(Rejected, match="captcha_unavailable"):
        b.mutate(
            "registration",
            "flow_start",
            {
                "email": "x@example.invalid",
                "password": PASSWORD,
                "name": None,
                "tab_id": b.tab,
                "confirmation": CONFIRMATION,
                "captcha": {"token": "local-unavailable"},
            },
        )
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM auth_flows")) == 0


def test_recovery_completion_and_two_address_email_change(engine: Engine) -> None:
    b, _ = registered(engine)
    old_session = dict(b.cookies)
    b.now += timedelta(seconds=61)
    recovery = Browser(
        AuthService(engine, settings=replace(b.service.settings, registration_enabled=False))
    )
    recovery.now = b.now
    recovery.call("session")
    flow = recovery.mutate(
        "recovery",
        "flow_start",
        {
            "email": "person@example.invalid",
            "tab_id": recovery.tab,
            "captcha": {"token": "local-success"},
        },
    )
    recovery.now += OTP_RESEND_DELAY
    recovery.mutate(
        "resend",
        "flow_resend",
        {"recipient": "primary", "captcha": {"token": "local-success"}},
        flow["id"],
    )
    recovery.mutate(
        "verify",
        "flow_verify",
        {"recipient": "primary", "code": code(engine, flow["id"])},
        flow["id"],
    )
    assert recovery.call("flow", target=flow["id"])["step"] == "new_password"
    with pytest.raises(Rejected, match="^password_distinct_characters$"):
        recovery.mutate(
            "recoveryComplete",
            "flow_complete",
            {"new_password": SHORT_REPEATED_PASSWORD},
            flow["id"],
        )
    recovery.mutate(
        "recoveryComplete",
        "flow_complete",
        {"new_password": "Recovery synthetic phrase 2026"},
        flow["id"],
    )
    assert recovery.call("session")["authenticated"]
    b.cookies = old_session
    assert not b.call("session")["authenticated"]
    # Регистрация и два кода восстановления исчерпали бюджет старого адреса.
    recovery.now += timedelta(seconds=CODE_MAIL_WINDOW["address"][1])
    change = recovery.mutate(
        "emailChange",
        "flow_start",
        {
            "tab_id": recovery.tab,
            "current_password": "Recovery synthetic phrase 2026",
            "new_email": "changed@example.invalid",
            "captcha": {"token": "local-success"},
        },
    )
    recovery.mutate(
        "verify",
        "flow_verify",
        {"recipient": "old", "code": code(engine, change["id"], "old")},
        change["id"],
    )
    assert recovery.call("session")["profile"]["email"] == "person@example.invalid"
    recovery.mutate(
        "verify",
        "flow_verify",
        {"recipient": "new", "code": code(engine, change["id"], "new")},
        change["id"],
    )
    assert recovery.call("session")["profile"]["email"] == "changed@example.invalid"


def verify_registration(
    engine: Engine, b: Browser, flow: dict[str, Any], permit: dict[str, Any]
) -> str:
    try:
        b.call(
            "verify",
            {"operation": permit, "recipient": "primary", "code": code(engine, flow["id"])},
            flow["id"],
        )
        return "ok"
    except Rejected as error:
        return error.code


def test_double_verify_and_parallel_registration_have_one_winner(engine: Engine) -> None:
    from concurrent.futures import ThreadPoolExecutor

    service = AuthService(engine)
    first, second = Browser(service), Browser(service)
    first.call("session")
    second.call("session")
    f1, f2 = first.start(), second.start()
    p1 = first.call("permit", {"kind": "flow_verify", "target_id": f1["id"]})
    p2 = second.call("permit", {"kind": "flow_verify", "target_id": f2["id"]})

    # Независимые вызовы в потоках сохраняют конкуренцию реальных транзакций.
    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(verify_registration, engine, first, f1, p1)
        c = pool.submit(verify_registration, engine, second, f2, p2)
        assert sorted([a.result(), c.result()]) == ["email_unavailable", "ok"]
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM accounts")) == 1


def test_resend_budget_and_captcha_manual_deadline(engine: Engine) -> None:
    b = Browser(AuthService(engine))
    b.call("session")
    flow = b.start()
    with pytest.raises(Rejected, match="rate_limited"):
        b.mutate(
            "resend",
            "flow_resend",
            {"recipient": "primary", "captcha": {"token": "local-success"}},
            flow["id"],
        )
    for _ in range(2):
        b.now += timedelta(seconds=61)
        b.mutate(
            "resend",
            "flow_resend",
            {"recipient": "primary", "captcha": {"token": "local-success"}},
            flow["id"],
        )
    b.now += timedelta(seconds=61)
    with pytest.raises(Rejected, match="rate_limited"):
        b.mutate(
            "resend",
            "flow_resend",
            {"recipient": "primary", "captcha": {"token": "local-success"}},
            flow["id"],
        )
    with engine.begin() as db:
        db.execute(
            text("UPDATE service_control SET captcha_disabled_until=:until"),
            {"until": b.now + timedelta(seconds=60)},
        )
    other = Browser(b.service)
    other.now = b.now
    other.call("session")
    other.mutate(
        "registration",
        "flow_start",
        {
            "email": "other@example.invalid",
            "password": PASSWORD,
            "name": None,
            "tab_id": other.tab,
            "confirmation": CONFIRMATION,
            "captcha": {"token": None},
        },
    )
    other.now += timedelta(seconds=61)
    with pytest.raises(Rejected, match="captcha_unavailable"):
        other.mutate(
            "recovery",
            "flow_start",
            {"email": "other@example.invalid", "tab_id": other.tab, "captcha": {"token": None}},
        )


def test_session_idle_absolute_and_activity_are_independent(engine: Engine) -> None:
    b, _ = registered(engine)
    b.now += timedelta(days=29)
    assert b.call("session")["authenticated"]
    b.mutate("activity", "session_activity")
    b.now += timedelta(days=29)
    assert b.call("session")["authenticated"]
    b.mutate("activity", "session_activity")
    b.now += timedelta(days=29)
    assert b.call("session")["authenticated"]
    b.mutate("activity", "session_activity")
    b.now = NOW + timedelta(days=90)
    assert not b.call("session")["authenticated"]


def test_http_origin_csrf_validation_and_no_store_hide_input(engine: Engine) -> None:
    from fastapi.testclient import TestClient

    from peakflow.app import create_app

    with TestClient(create_app(engine=engine), base_url="http://127.0.0.1:5173") as client:
        response = client.get("/api/v1/session")
        assert response.status_code == 200
        csrf = response.json()["csrf_token"]
        assert "HttpOnly" in response.headers["set-cookie"]
        assert response.headers["cache-control"] == "no-store"
        for origin, token, expected in [
            ("http://evil.invalid", csrf, "origin_rejected"),
            ("http://127.0.0.1:5173", "bad", "csrf_failed"),
        ]:
            r = client.post(
                "/api/v1/operations/permits",
                json={"kind": "login", "target_id": None},
                headers={"Origin": origin, "X-CSRF-Token": token},
            )
            assert r.json()["code"] == expected
        r = client.post(
            "/api/v1/auth/login",
            json={"password": "synthetic-private-marker"},
            headers={"Origin": "http://127.0.0.1:5173", "X-CSRF-Token": csrf},
        )
        assert r.status_code == 422
        assert "synthetic-private-marker" not in r.text
        assert r.headers["cache-control"] == "no-store"
        assert client.get("/api/v1/account").status_code == 403


def test_password_pause_window_can_start_again_after_expiry(engine: Engine) -> None:
    b, _ = registered(engine)
    for _cycle in range(2):
        for _ in range(5):
            with pytest.raises(Rejected, match="credentials_invalid"):
                b.mutate(
                    "login",
                    "login",
                    {
                        "email": "person@example.invalid",
                        "password": "Wrong synthetic phrase 2026",
                        "captcha": {"token": "local-success"},
                    },
                )
        with pytest.raises(Rejected, match="rate_limited"):
            b.mutate(
                "login",
                "login",
                {
                    "email": "person@example.invalid",
                    "password": PASSWORD,
                    "captcha": {"token": "local-success"},
                },
            )
        b.now += timedelta(minutes=16)


def verify_same_permit(
    b: Browser, data: dict[str, Any], flow_id: str, cookies: dict[str, str]
) -> tuple[dict[str, Any], dict[str, str]]:
    return b.service.handle(
        "verify", data, flow_id, cookies, b.csrf, "http://127.0.0.1:5173", "127.0.0.1", b.now
    )


def test_double_verify_same_permit_does_not_issue_second_session(engine: Engine) -> None:
    from concurrent.futures import ThreadPoolExecutor

    b = Browser(AuthService(engine))
    b.call("session")
    flow = b.start()
    permit = b.call("permit", {"kind": "flow_verify", "target_id": flow["id"]})
    cookies = dict(b.cookies)
    data = {"operation": permit, "recipient": "primary", "code": code(engine, flow["id"])}

    # Один снимок cookie/permit для двух вызовов: только победитель выдаёт session-cookie.
    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(verify_same_permit, b, data, flow["id"], cookies)
        c = pool.submit(verify_same_permit, b, data, flow["id"], cookies)
        outcomes = [a.result(), c.result()]
    assert sum(bool(cookies.get("session")) for _, cookies in outcomes) == 1
    assert all(result["step"] == "completed" for result, _ in outcomes)
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM sessions")) == 1


def test_tampered_permit_and_changed_payload_are_rejected(engine: Engine) -> None:
    b = Browser(AuthService(engine))
    b.call("session")
    flow = b.start()
    permit = b.call("permit", {"kind": "flow_verify", "target_id": flow["id"]})
    otp = code(engine, flow["id"])
    with pytest.raises(Rejected, match="operation_expired"):
        b.call(
            "verify",
            {
                "operation": {**permit, "permit": permit["permit"] + "x"},
                "recipient": "primary",
                "code": otp,
            },
            flow["id"],
        )
    data = {"operation": permit, "recipient": "primary", "code": otp}
    b.call("verify", data, flow["id"])
    with pytest.raises(Rejected, match="operation_payload_changed"):
        b.call("verify", {**data, "code": "999999" if otp != "999999" else "000000"}, flow["id"])


def test_profile_receipt_has_revision_and_activity_replay_preserves_time(engine: Engine) -> None:
    b, _ = registered(engine)
    result = b.mutate(
        "profileUpdate", "profile_update", {"name": "Synthetic name", "expected_revision": 1}
    )
    assert result["resource_revision"] == 2
    b.now += timedelta(days=1)
    permit = b.permit("session_activity")
    b.call("activity", {"operation": permit})
    b.now += timedelta(minutes=1)
    b.call("activity", {"operation": permit})
    with engine.connect() as db:
        assert db.scalar(
            text("SELECT last_activity_at FROM sessions WHERE revoked_at IS NULL")
        ) == NOW + timedelta(days=1)


def test_expired_browser_does_not_shorten_later_full_login(engine: Engine) -> None:
    b, _ = registered(engine)
    b.now += timedelta(days=89)
    b.mutate(
        "login",
        "login",
        {
            "email": "person@example.invalid",
            "password": PASSWORD,
            "captcha": {"token": "local-success"},
        },
    )
    b.now += timedelta(days=2)
    assert b.call("session")["authenticated"] is True
    assert b.call("account")["email"] == "person@example.invalid"


def test_expiry_cleanup_clears_sensitive_flow_without_resetting_hourly_budget(
    engine: Engine,
) -> None:
    from peakflow.auth.local import cleanup

    b = Browser(AuthService(engine))
    b.call("session")
    flow = b.start()
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM outbox")) == 1
        raw = db.scalar(text("SELECT ciphertext FROM mail_payloads"))
        assert b"person@example.invalid" not in raw
        assert PASSWORD.encode() not in raw
    b.now += timedelta(minutes=11)
    cleanup(engine, b.now)
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM mail_payloads")) == 0
        assert db.scalar(text("SELECT count(*) FROM rate_events")) > 0
    # Регистрация всё ещё действует час, код сам истёк через 10 минут.
    assert b.call("flow", target=flow["id"])["step"] == "code"
    b.now += timedelta(minutes=50)
    cleanup(engine, b.now)
    assert b.call("flow", target=flow["id"])["step"] == "expired"
    with engine.connect() as db:
        assert db.scalar(text("SELECT pending_password_hash FROM auth_flows")) is None
        assert db.scalar(text("SELECT email FROM auth_flows")) is None
        assert db.scalar(text("SELECT count(*) FROM auth_codes")) == 0


def test_registration_does_not_promote_another_pending_password(engine: Engine) -> None:
    from peakflow.auth.passwords import password_matches

    service = AuthService(engine)
    attacker, owner = Browser(service), Browser(service)
    attacker.call("session")
    owner.call("session")
    malicious = attacker.start()
    real = owner.mutate(
        "registration",
        "flow_start",
        {
            "email": "person@example.invalid",
            "password": "Owner synthetic passphrase 2026",
            "name": None,
            "tab_id": owner.tab,
            "confirmation": CONFIRMATION,
            "captcha": {"token": "local-success"},
        },
    )
    wrong_flow_code = code(engine, malicious["id"])
    real_code = code(engine, real["id"])
    if wrong_flow_code != real_code:
        with pytest.raises(Rejected, match="code_invalid"):
            owner.mutate(
                "verify",
                "flow_verify",
                {"recipient": "primary", "code": wrong_flow_code},
                real["id"],
            )
    owner.mutate("verify", "flow_verify", {"recipient": "primary", "code": real_code}, real["id"])
    with engine.connect() as db:
        encoded = db.scalar(text("SELECT password_hash FROM accounts"))
        assert password_matches(encoded, "Owner synthetic passphrase 2026")
        assert not password_matches(encoded, PASSWORD)


def test_permit_cannot_reapply_after_receipt_deletion(engine: Engine) -> None:
    b, _ = registered(engine)
    permit = b.permit("profile_update")
    data = {"operation": permit, "expected_revision": 1, "name": "Synthetic immutable outcome"}
    b.call("profileUpdate", data)
    with engine.begin() as db:
        db.execute(text("DELETE FROM operation_receipts"))
    b.now += timedelta(hours=2)
    with pytest.raises(Rejected, match="operation_expired"):
        b.call("profileUpdate", data)
    assert b.call("account")["revision"] == 2


class DriverFailure:
    """Имитировать произвольные приватные детали драйвера без глобального маркера."""

    def __init__(self, marker: str) -> None:
        self.marker = marker

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        from sqlalchemy.exc import DBAPIError

        raise DBAPIError("synthetic statement " + self.marker, {}, Exception(self.marker), False)


class PasswordWorkClock:
    """Перевести часы внутри Argon2, чтобы admission не использовал прежний момент."""

    def __init__(self) -> None:
        self.now = NOW

    def hash_then_advance(self, value: str) -> str:
        from peakflow.auth.passwords import password_hash

        result = password_hash(value)
        self.now = NOW + timedelta(hours=1, seconds=1)
        return result


def test_invalid_input_and_driver_failure_do_not_log_private_markers(
    engine: Engine,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import logging

    from fastapi.testclient import TestClient

    from peakflow.app import create_app

    marker = "SYNTHETIC-PRIVATE-MARKER-2026"
    caplog.set_level(logging.INFO)
    with TestClient(create_app(engine=engine), base_url="http://127.0.0.1:5173") as client:
        client.get("/api/v1/session")
        response = client.post(
            "/api/v1/auth/login",
            json={"password": marker, marker: marker},
            headers={"Origin": "http://127.0.0.1:5173"},
        )
        assert response.status_code == 422
        assert marker not in response.text
        assert all(set(field) == {"field", "code"} for field in response.json()["errors"])
        monkeypatch.setattr(AuthService, "handle", DriverFailure(marker))
        response = client.get("/api/v1/session")
        assert response.status_code == 503
        assert marker not in response.text
    assert marker not in caplog.text
    captured = capsys.readouterr()
    assert marker not in captured.out + captured.err


def test_resend_keeps_original_deadline_and_does_not_reset_shared_code_failures(
    engine: Engine,
) -> None:
    b = Browser(AuthService(engine))
    b.call("session")
    flow = b.start()
    original_deadline = flow["expires_at"]
    for batch in range(2):
        otp = code(engine, flow["id"])
        wrong = "999999" if otp != "999999" else "000000"
        for _ in range(3):
            with pytest.raises(Rejected, match="code_invalid"):
                b.mutate(
                    "verify", "flow_verify", {"recipient": "primary", "code": wrong}, flow["id"]
                )
        if batch == 0:
            b.now += timedelta(seconds=61)
            flow = b.mutate(
                "resend",
                "flow_resend",
                {"recipient": "primary", "captcha": {"token": "local-success"}},
                flow["id"],
            )
            assert flow["expires_at"] == original_deadline
    b.now += timedelta(seconds=61)
    b.mutate(
        "resend",
        "flow_resend",
        {"recipient": "primary", "captcha": {"token": "local-success"}},
        flow["id"],
    )
    with pytest.raises(Rejected, match="rate_limited"):
        b.mutate(
            "verify",
            "flow_verify",
            {"recipient": "primary", "code": code(engine, flow["id"])},
            flow["id"],
        )


def test_email_change_password_failure_does_not_penalize_new_address(engine: Engine) -> None:
    from peakflow.errors import Rejected
    from peakflow.security.primitives import mac

    b, _ = registered(engine)
    with pytest.raises(Rejected, match="credentials_invalid"):
        b.mutate(
            "emailChange",
            "flow_start",
            {
                "tab_id": b.tab,
                "new_email": "untouched@example.invalid",
                "current_password": "Wrong synthetic phrase 2026",
                "captcha": {"token": "local-success"},
            },
        )
    key = mac("subject", "address:untouched@example.invalid")
    with engine.connect() as db:
        assert (
            db.scalar(
                text("SELECT password_failures FROM rate_subjects WHERE subject_hash=:key"),
                {"key": key},
            )
            == 0
        )


def test_taken_email_is_rejected_before_flow_codes_and_mail(engine: Engine) -> None:
    """Нормализованный занятый адрес не создаёт даже письмо на прежнюю почту."""
    browser, _ = registered(engine)
    taken = Browser(browser.service)
    taken.call("session")
    flow = taken.start("taken@example.invalid")
    taken.mutate(
        "verify",
        "flow_verify",
        {
            "recipient": "primary",
            "code": code(engine, flow["id"]),
        },
        flow["id"],
    )
    with engine.connect() as db:
        before = tuple(
            db.scalar(text(f"SELECT count(*) FROM {table}"))
            for table in (
                "auth_flows",
                "auth_codes",
                "mail_jobs",
                "mail_payloads",
                "outbox",
            )
        )
    with pytest.raises(Rejected, match="email_unavailable"):
        browser.mutate(
            "emailChange",
            "flow_start",
            {
                "tab_id": browser.tab,
                "new_email": "TAKEN@EXAMPLE.INVALID",
                "current_password": PASSWORD,
                "captcha": {"token": "local-success"},
            },
        )
    with engine.connect() as db:
        after = tuple(
            db.scalar(text(f"SELECT count(*) FROM {table}"))
            for table in (
                "auth_flows",
                "auth_codes",
                "mail_jobs",
                "mail_payloads",
                "outbox",
            )
        )
    assert after == before


@pytest.mark.parametrize(
    ("email", "error"),
    [
        ("two..dots@example.invalid", "email_invalid"),
        ("иван@example.invalid", "email_local_part_unsupported"),
    ],
)
def test_invalid_email_is_rejected_before_registration_effects(
    engine: Engine, email: str, error: str
) -> None:
    browser = Browser(AuthService(engine))
    browser.call("session")
    with pytest.raises(Rejected, match=error):
        browser.start(email)
    with engine.connect() as db:
        for table in ("auth_flows", "auth_codes", "mail_jobs", "mail_payloads", "outbox"):
            assert db.scalar(text(f"SELECT count(*) FROM {table}")) == 0


def test_new_email_supports_ascii_local_part_with_idn_domain(engine: Engine) -> None:
    browser = Browser(AuthService(engine))
    browser.call("session")
    flow = browser.start("ivan+peakflow@пример.invalid")
    with engine.connect() as db:
        assert (
            db.scalar(text("SELECT email FROM auth_flows WHERE id=:id"), {"id": flow["id"]})
            == "ivan+peakflow@xn--e1afmkfd.invalid"
        )
        assert db.scalar(text("SELECT count(*) FROM mail_jobs")) == 1


def test_existing_unicode_email_can_log_in_but_recovery_creates_no_mail(engine: Engine) -> None:
    registered(engine)
    address = "иван@example.invalid"
    with engine.begin() as db:
        db.execute(text("UPDATE accounts SET email=:email, email_key=:email"), {"email": address})
        initial_jobs = db.scalar(text("SELECT count(*) FROM mail_jobs"))

    browser = Browser(AuthService(engine))
    browser.call("session")
    browser.mutate(
        "login",
        "login",
        {"email": address, "password": PASSWORD, "captcha": {"token": "local-success"}},
    )
    assert browser.call("session")["authenticated"] is True

    anonymous = Browser(browser.service)
    anonymous.call("session")
    recovery = anonymous.mutate(
        "recovery",
        "flow_start",
        {"email": address, "tab_id": anonymous.tab, "captcha": {"token": "local-success"}},
    )
    assert recovery["step"] == "code"
    assert recovery["codes"]["primary"] is not None
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM mail_jobs")) == initial_jobs


def test_pending_registration_cannot_resend_or_confirm_unsupported_email(engine: Engine) -> None:
    browser = Browser(AuthService(engine))
    browser.call("session")
    flow = browser.start()
    otp = code(engine, flow["id"])
    address = "иван@example.invalid"
    with engine.begin() as db:
        db.execute(
            text("UPDATE auth_flows SET email=:email, email_key=:email WHERE id=:id"),
            {"email": address, "id": flow["id"]},
        )
    browser.now += OTP_RESEND_DELAY
    with pytest.raises(Rejected, match="email_unavailable"):
        browser.mutate(
            "resend",
            "flow_resend",
            {"recipient": "primary", "captcha": {"token": "local-success"}},
            flow["id"],
        )
    with pytest.raises(Rejected, match="email_unavailable"):
        browser.mutate("verify", "flow_verify", {"recipient": "primary", "code": otp}, flow["id"])
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM accounts")) == 0
        assert db.scalar(text("SELECT count(*) FROM mail_jobs")) == 1


@pytest.mark.parametrize("first_recipient", ["old", "new"])
def test_email_change_rechecks_address_taken_while_confirming(
    engine: Engine,
    first_recipient: str,
) -> None:
    """Ранняя доступность не разрешает захватить адрес, занятый во время ввода кодов."""
    browser, _ = registered(engine)
    change = browser.mutate(
        "emailChange",
        "flow_start",
        {
            "tab_id": browser.tab,
            "new_email": "later@example.invalid",
            "current_password": PASSWORD,
            "captcha": {"token": "local-success"},
        },
    )
    browser.mutate(
        "verify",
        "flow_verify",
        {
            "recipient": first_recipient,
            "code": code(engine, change["id"], first_recipient),
        },
        change["id"],
    )
    other = Browser(browser.service)
    other.call("session")
    registration = other.start("later@example.invalid")
    other.mutate(
        "verify",
        "flow_verify",
        {
            "recipient": "primary",
            "code": code(engine, registration["id"]),
        },
        registration["id"],
    )
    last_recipient = "new" if first_recipient == "old" else "old"
    with pytest.raises(Rejected, match="email_unavailable"):
        browser.mutate(
            "verify",
            "flow_verify",
            {
                "recipient": last_recipient,
                "code": code(engine, change["id"], last_recipient),
            },
            change["id"],
        )
    assert browser.call("session")["profile"]["email"] == "person@example.invalid"
    assert other.call("session")["profile"]["email"] == "later@example.invalid"


def test_new_registration_after_deletion_has_new_owner_and_old_session_has_no_access(
    engine: Engine,
) -> None:
    from peakflow.errors import Rejected
    from peakflow.security.primitives import mac

    old, _ = registered(engine)
    old_id = old.call("account")["id"]
    with engine.begin() as db:
        db.execute(
            text("UPDATE accounts SET deleted_at=:now WHERE id=:id"), {"now": NOW, "id": old_id}
        )
    assert not old.call("session")["authenticated"]
    new = Browser(old.service)
    new.now += timedelta(seconds=61)
    new.call("session")
    flow = new.start()
    new.mutate(
        "verify",
        "flow_verify",
        {"recipient": "primary", "code": code(engine, flow["id"])},
        flow["id"],
    )
    assert new.call("account")["id"] != old_id
    with pytest.raises(Rejected, match="authentication_required"):
        old.call("account")
    with engine.connect() as db:
        key = mac("subject", "address:person@example.invalid")
        assert (
            db.scalar(
                text(
                    "SELECT count(*) FROM rate_events "
                    "WHERE subject_hash=:key AND action='code_mail'"
                ),
                {"key": key},
            )
            == 2
        )


def test_final_admission_uses_fresh_time_after_password_work(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = PasswordWorkClock()
    b = Browser(AuthService(engine, clock=lambda: clock.now))
    b.call("session")
    permit = b.call("permit", {"kind": "flow_start", "target_id": None})
    # Время меняется именно внутри дорогостоящей подготовки, после первого admission.
    monkeypatch.setattr("peakflow.auth.password_attempts.password_hash", clock.hash_then_advance)
    with pytest.raises(Rejected, match="operation_expired"):
        b.call(
            "registration",
            {
                "operation": permit,
                "email": "late@example.invalid",
                "password": PASSWORD,
                "name": None,
                "tab_id": b.tab,
                "confirmation": CONFIRMATION,
                "captcha": {"token": "local-success"},
            },
        )
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM auth_flows")) == 0


class ChangeCredentialAfterCheck:
    """Зафиксировать конкурентную запись в момент, когда Argon2 уже дал успех."""

    def __init__(self, engine: Engine, owner: UUID, change_hash: bool) -> None:
        """Выбрать синтетического владельца и поле для конкурентной записи."""
        self.engine = engine
        self.owner = owner
        self.change_hash = change_hash

    def __call__(self, encoded: str, value: str) -> bool:
        """Вернуть успех старой проверки после commit изменения владельца."""
        from peakflow.auth.passwords import password_hash, password_matches

        assert password_matches(encoded, value)
        with self.engine.begin() as db:
            # Если первая транзакция ещё держит account lock, тест завершится отказом SQL.
            db.execute(text(f"SET LOCAL lock_timeout='{POSTGRES_LOCK_TIMEOUT_MS}ms'"))
            if self.change_hash:
                db.execute(
                    text("UPDATE accounts SET password_hash=:hash WHERE id=:id"),
                    {
                        "hash": password_hash("Different synthetic passphrase 2026"),
                        "id": self.owner,
                    },
                )
            else:
                db.execute(
                    text("UPDATE accounts SET security_revision=security_revision+1 WHERE id=:id"),
                    {"id": self.owner},
                )
        return True


@pytest.mark.parametrize("change_hash", [True, False], ids=["hash", "security-revision"])
def test_login_rechecks_credential_after_password_work(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, change_hash: bool
) -> None:
    owner, _ = registered(engine)
    browser = Browser(AuthService(engine))
    browser.call("session")
    monkeypatch.setattr(
        "peakflow.auth.password_attempts.password_matches",
        ChangeCredentialAfterCheck(engine, UUID(owner.call("account")["id"]), change_hash),
    )
    with pytest.raises(Rejected, match="credentials_invalid"):
        browser.mutate(
            "login",
            "login",
            {
                "email": "person@example.invalid",
                "password": PASSWORD,
                "captcha": {"token": "local-success"},
            },
        )
    assert browser.call("session")["authenticated"] is False
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM sessions")) == 1
        assert db.scalar(text("SELECT count(*) FROM operation_receipts WHERE kind='login'")) == 0


def test_receipt_records_owner_after_registration_login_and_security_change(engine: Engine) -> None:
    """До login permit относится к A; после эффекта receipt принадлежит B, а не A."""
    first, _ = registered(engine)
    first_id = first.call("account")["id"]
    second = Browser(first.service)
    second.call("session")
    flow = second.start("second@example.invalid")
    verify = second.call("permit", {"kind": "flow_verify", "target_id": flow["id"]})
    second.call(
        "verify",
        {"operation": verify, "recipient": "primary", "code": code(engine, flow["id"])},
        flow["id"],
    )
    second_id = second.call("account")["id"]
    assert first_id != second_id
    login = first.call("permit", {"kind": "login", "target_id": None})
    first.call(
        "login",
        {
            "operation": login,
            "email": "second@example.invalid",
            "password": PASSWORD,
            "captcha": {"token": "local-success"},
        },
    )
    changed = first.permit("password_change")
    result = first.call(
        "passwordChange",
        {
            "operation": changed,
            "current_password": PASSWORD,
            "new_password": "New synthetic phrase for owner 2026",
        },
    )
    assert result["resource_revision"] is None
    with engine.connect() as db:
        for operation in (verify, login, changed):
            owner = db.scalar(
                text("SELECT account_id FROM operation_receipts WHERE operation_id=:id"),
                {"id": operation["operation_id"]},
            )
            assert str(owner) == second_id
    profile = first.mutate("profileUpdate", "profile_update", {"expected_revision": 1, "name": "B"})
    assert profile["resource_revision"] == 2
    assert profile["measurements_revision"] is None
    assert profile["comparison_revision"] is None


def test_account_delete_revokes_access_and_new_registration_has_no_right(engine: Engine) -> None:
    """Удаление через сценарий освобождает email и не передаёт право новому UUID."""
    old, _ = registered(engine)
    owner = old.call("account")["id"]
    with engine.begin() as db:
        db.execute(text("UPDATE accounts SET report_quota_exempt=true WHERE id=:id"), {"id": owner})
    old.mutate("accountDelete", "account_delete", {"current_password": PASSWORD})
    assert old.call("session")["authenticated"] is False
    with pytest.raises(Rejected, match="authentication_required"):
        old.call("account")
    new = Browser(old.service)
    new.call("session")
    flow = new.start()
    new.mutate(
        "verify",
        "flow_verify",
        {"recipient": "primary", "code": code(engine, flow["id"])},
        flow["id"],
    )
    assert new.call("account")["id"] != owner
    from sqlalchemy.orm import Session

    from peakflow.accounts.deletion import purge
    from peakflow.db.queries import Queries

    with Session(engine) as session, session.begin():
        purge(Queries(session), NOW)
    assert new.call("session")["authenticated"] is True
    with engine.connect() as db:
        assert db.execute(
            text("SELECT account_id, deleted_at FROM backup_account_deletions")
        ).one() == (UUID(owner), NOW)
        assert (
            db.scalar(text("SELECT report_quota_exempt FROM accounts WHERE deleted_at IS NULL"))
            is False
        )
        assert (
            db.scalar(
                text("SELECT count(*) FROM sessions WHERE account_id=:id AND revoked_at IS NULL"),
                {"id": owner},
            )
            == 0
        )


def test_account_delete_rejects_wrong_password_and_foreign_browser(engine: Engine) -> None:
    b, _ = registered(engine)
    with pytest.raises(Rejected, match="credentials_invalid"):
        b.mutate(
            "accountDelete", "account_delete", {"current_password": "Wrong synthetic phrase 2026"}
        )
    assert b.call("session")["authenticated"] is True
    permit = b.permit("account_delete")
    foreign = Browser(b.service)
    foreign.call("session")
    with pytest.raises(Rejected, match="operation_expired"):
        foreign.call("accountDelete", {"current_password": PASSWORD, "operation": permit})
    assert b.call("session")["authenticated"] is True
