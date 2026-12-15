"""Капча проверяется вне locks и учитывается независимо от результата auth."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from threading import Barrier
from typing import Any

import pytest
from sqlalchemy import Engine, text
from test_auth import PASSWORD, Browser, code, registered
from test_auth import engine as engine

from peakflow.auth.service import AuthService
from peakflow.config import Settings
from peakflow.errors import Rejected

pytestmark = [pytest.mark.integration, pytest.mark.allow_hosts(["127.0.0.1"])]


def real_settings() -> Settings:
    return Settings(
        "development",
        captcha_mode="smartcaptcha",
        captcha_site_key="synthetic-public",
        captcha_secret="synthetic-private",
        captcha_hosts=("example.invalid",),
        registration_enabled=True,
    )


class ValidationReply:
    """Минимальный ответ для транзакционной проверки, без внешнего HTTP."""

    status = 200

    def __init__(self, result: object) -> None:
        self.raw = json.dumps(result).encode()

    def __enter__(self) -> ValidationReply:
        return self

    def __exit__(self, *args: Any) -> None:
        pass

    def read(self, limit: int) -> bytes:
        return self.raw[:limit]


class UnlockedValidation:
    """Потребить одноразовый токен при доказанном отсутствии browser/account locks."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.calls = 0
        self.used: set[bytes] = set()

    def open(self, request: Any, timeout: int) -> ValidationReply:
        with self.engine.begin() as db:
            db.execute(text("SELECT id FROM browser_contexts FOR UPDATE NOWAIT"))
            db.execute(text("SELECT id FROM accounts FOR UPDATE NOWAIT"))
            db.execute(text("SELECT id FROM service_control FOR UPDATE NOWAIT"))
        self.calls += 1
        status = "failed" if request.data in self.used else "ok"
        self.used.add(request.data)
        return ValidationReply({"status": status, "host": "example.invalid"})


def count(engine: Engine) -> int:
    with engine.connect() as db:
        return int(db.scalar(text("SELECT successful FROM captcha_usage")) or 0)


def test_success_is_counted_once_and_survives_bad_password(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original, _ = registered(engine)
    assert count(engine) == 0
    opener = UnlockedValidation(engine)
    monkeypatch.setattr("peakflow.auth.captcha.build_opener", lambda *args: opener)
    b = Browser(AuthService(engine, settings=real_settings()))
    b.call("session")
    assert b.call("captchaConfig") == {"mode": "smartcaptcha", "site_key": "synthetic-public"}
    permit = b.call("permit", {"kind": "login", "target_id": None})
    data = {
        "email": "person@example.invalid",
        "password": PASSWORD,
        "captcha": {"token": "synthetic-first"},
        "operation": permit,
    }
    assert b.call("login", data)["authenticated"]
    assert count(engine) == 1
    assert b.call("login", data)["authenticated"]
    assert opener.calls == count(engine) == 1
    with pytest.raises(Rejected, match="captcha_rejected"):
        b.mutate("login", "login", {**data, "captcha": {"token": "synthetic-first"}})
    with pytest.raises(Rejected, match="credentials_invalid"):
        b.mutate(
            "login",
            "login",
            {
                **data,
                "password": "Wrong synthetic phrase 2026",
                "captcha": {"token": "synthetic-second"},
            },
        )
    assert count(engine) == 2
    assert original.call("session")["authenticated"]


def test_operator_exception_expires_and_client_cannot_enable_local_mode(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    b = Browser(AuthService(engine, settings=real_settings()))
    b.call("session")
    with engine.begin() as db:
        db.execute(
            text("UPDATE service_control SET captcha_disabled_until=:until"),
            {"until": b.now + timedelta(minutes=15)},
        )
    assert b.call("captchaConfig")["mode"] == "disabled"
    assert b.start()["step"] == "code"
    assert count(engine) == 0
    b.now += timedelta(minutes=16)
    assert b.call("captchaConfig")["mode"] == "smartcaptcha"
    with pytest.raises(Rejected, match="captcha_rejected"):
        b.start("other@example.invalid")
    assert count(engine) == 0
    # Замена клиентского Host не выбирает локальный адаптер сервера.
    with pytest.raises(Rejected, match="origin_rejected"):
        b.service.handle(
            "login", {}, None, b.cookies, b.csrf, "https://attacker.invalid", "127.0.0.1", b.now
        )


def test_registration_switch_gates_smartcaptcha_before_provider_call(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """В открытом режиме форма и код проходят обычный путь с проверкой провайдера."""
    opener = UnlockedValidation(engine)
    monkeypatch.setattr("peakflow.auth.captcha.build_opener", lambda *args: opener)
    open_settings = real_settings()
    browser = Browser(AuthService(engine, settings=open_settings))
    browser.call("session")
    data = {**browser.registration_data(), "captcha": {"token": "synthetic-start"}}
    flow = browser.mutate("registration", "flow_start", data)
    assert opener.calls == count(engine) == 1

    browser.service = AuthService(
        engine, settings=replace(open_settings, registration_enabled=False)
    )
    browser.now += timedelta(minutes=1)
    with pytest.raises(Rejected, match="registration_closed"):
        browser.mutate(
            "resend",
            "flow_resend",
            {"recipient": "primary", "captcha": {"token": "synthetic-resend"}},
            flow["id"],
        )
    assert opener.calls == count(engine) == 1

    browser.service = AuthService(engine, settings=open_settings)
    browser.mutate(
        "verify",
        "flow_verify",
        {"recipient": "primary", "code": code(engine, flow["id"])},
        flow["id"],
    )
    assert browser.call("session")["authenticated"]


def test_admin_counter_is_protected_and_local_checks_do_not_increment(engine: Engine) -> None:
    from test_admin import owner

    admin, _ = owner(engine)
    assert admin.overview().json()["captcha_successful"] == 0
    with engine.begin() as db:
        db.execute(text("UPDATE captcha_usage SET successful=123"))
    assert admin.overview().json()["captcha_successful"] == 123
    ordinary, _ = registered(engine)
    assert count(engine) == 123
    assert ordinary.call("captchaConfig")["mode"] == "local"


def test_http_client_cannot_select_local_mode(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_admin import AdminBrowser

    monkeypatch.setattr("peakflow.api.bootstrap.load_settings", real_settings)
    browser = AdminBrowser(engine)
    config = browser.client.get("/api/v1/auth/captcha")
    assert config.status_code == 200
    assert config.json() == {"mode": "smartcaptcha", "site_key": "synthetic-public"}
    assert "synthetic-private" not in config.text
    assert browser.overview().status_code == 403
    permit = browser.post("/operations/permits", {"kind": "login", "target_id": None})
    body = {
        "email": "person@example.invalid",
        "password": PASSWORD,
        "captcha": {"token": "local-success"},
        "operation": permit.json(),
    }
    response = browser.post("/auth/login", body)
    assert response.json()["code"] == "captcha_rejected"
    response = browser.post("/auth/login", {**body, "captcha_verified": True})
    assert response.status_code == 422
    assert count(engine) == 0


class ParallelValidation:
    """Дождаться двух проверок одновременно, не удерживая browser/account locks."""

    def __init__(self) -> None:
        self.barrier = Barrier(2)

    def open(self, request: Any, timeout: int) -> ValidationReply:
        self.barrier.wait(timeout=5)
        return ValidationReply({"status": "ok", "host": "example.invalid"})


def parallel_login(browser: Browser) -> bool:
    result = browser.mutate(
        "login",
        "login",
        {
            "email": "person@example.invalid",
            "password": PASSWORD,
            "captcha": {"token": "synthetic-" + browser.tab},
        },
    )
    return bool(result["authenticated"])


def test_concurrent_real_checks_never_lose_counter_updates(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registered(engine)
    opener = ParallelValidation()
    monkeypatch.setattr("peakflow.auth.captcha.build_opener", lambda *args: opener)
    service = AuthService(engine, settings=real_settings())
    browsers = [Browser(service), Browser(service)]
    for browser in browsers:
        browser.call("session")
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert all(pool.map(parallel_login, browsers))
    assert count(engine) == 2
