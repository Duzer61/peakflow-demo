"""Направленная конкуренция recovery/adminDelete, без случайного стресс-прогона."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event, current_thread
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, RowMapping
from sqlalchemy.exc import DBAPIError
from test_admin import AdminBrowser, owner
from test_auth import PASSWORD, Browser, registered
from test_auth import engine as engine

from peakflow.admin.access import RequestAccess, verify_password
from peakflow.admin.service import AdminService
from peakflow.config import LOCAL_COOKIE_PREFIX, LOCAL_ORIGIN
from peakflow.db.queries import Queries

pytestmark = [pytest.mark.integration, pytest.mark.allow_hosts(["127.0.0.1"])]
BARRIER_TIMEOUT_SECONDS = 5
RESULT_TIMEOUT_SECONDS = 2 * BARRIER_TIMEOUT_SECONDS


class RecoveryDeleteLocks:
    """Согласовать две реальные транзакции после фактического получения locks."""

    def __init__(self, target: UUID) -> None:
        self.target = target
        self.account_locked, self.owner_select = Event(), Event()
        self.original_one = Queries.one

    def one(self, repo: Queries, sql: str, **values: Any) -> RowMapping | None:
        recovery = current_thread().name.startswith("recovery-probe")
        if recovery and "FROM accounts WHERE email_key" in sql:
            self.owner_select.set()
        row = self.original_one(repo, sql, **values)
        if (
            not recovery
            and current_thread().name.startswith("delete-probe")
            and sql == "SELECT id FROM accounts WHERE id=:id FOR UPDATE"
            and str(values["id"]) == str(self.target)
        ):
            self.account_locked.set()
            assert self.owner_select.wait(timeout=BARRIER_TIMEOUT_SECONDS)
        return row


def start_another_recovery(browser: Browser) -> str:
    try:
        browser.mutate(
            "recovery",
            "flow_start",
            {
                "email": "person@example.invalid",
                "tab_id": str(uuid4()),
                "captcha": {"token": "local-success"},
            },
        )
        return "ok"
    except DBAPIError as error:
        return str(getattr(error.orig, "sqlstate", "unknown"))


def delete_recovery_owner(service: AdminService, browser: AdminBrowser, target: UUID) -> str:
    # HTTP-клиент уже выполнил явный login; для гонки вызывается тот же service,
    # сохраняя реальный парольный протокол, service/browser/account locks и delete.
    cookies = {
        name: browser.client.cookies.get(LOCAL_COOKIE_PREFIX + name, "")
        for name in ("browser", "session")
    }
    try:
        service.handle(
            "adminDelete",
            {
                "email": "person@example.invalid",
                "current_password": PASSWORD,
                "confirmed": True,
            },
            str(target),
            cookies,
            browser.headers["X-CSRF-Token"],
            LOCAL_ORIGIN,
            "127.0.0.1",
            service.clock(),
        )
        return "ok"
    except DBAPIError as error:
        return str(getattr(error.orig, "sqlstate", "unknown"))


def test_recovery_start_and_admin_delete_do_not_conflict_in_lock_order(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import UTC, datetime

    user, _ = registered(engine)
    target = UUID(user.call("account")["id"])
    boss, _ = owner(engine)
    # В исходнике owner нового recovery не входил в Context до flow lock.
    # Живой flow другого browser делает инверсию достижимой для adminDelete.
    user.now = datetime.now(UTC)
    browser = Browser(user.service)
    browser.now = user.now
    browser.call("session")
    browser.mutate(
        "recovery",
        "flow_start",
        {
            "email": "person@example.invalid",
            "tab_id": browser.tab,
            "captcha": {"token": "local-success"},
        },
    )
    cookies = {
        name: boss.client.cookies.get(LOCAL_COOKIE_PREFIX + name, "")
        for name in ("browser", "session")
    }
    proof = verify_password(
        engine,
        RequestAccess(cookies, boss.headers["X-CSRF-Token"], "127.0.0.1"),
        PASSWORD,
        lambda: user.now,
    )
    # Парольная подготовка admin завершена до старта гонки: иначе общий IP lock
    # сериализует ещё P, и финальная инверсия account/flow не будет достигнута.
    monkeypatch.setattr("peakflow.admin.service.verify_password", lambda *args, **kwargs: proof)
    gates = RecoveryDeleteLocks(target)
    monkeypatch.setattr(Queries, "one", lambda repo, sql, **values: gates.one(repo, sql, **values))
    service = AdminService(engine, clock=lambda: user.now)
    with (
        ThreadPoolExecutor(1, thread_name_prefix="delete-probe") as delete_pool,
        ThreadPoolExecutor(1, thread_name_prefix="recovery-probe") as recovery_pool,
    ):
        deletion = delete_pool.submit(delete_recovery_owner, service, boss, target)
        assert gates.account_locked.wait(timeout=BARRIER_TIMEOUT_SECONDS)
        recovery = recovery_pool.submit(start_another_recovery, browser)
        outcomes = [
            recovery.result(timeout=RESULT_TIMEOUT_SECONDS),
            deletion.result(timeout=RESULT_TIMEOUT_SECONDS),
        ]
    assert outcomes == ["ok", "ok"], f"SQL outcomes: {outcomes}"


class SecurityRecoveryLocks:
    """Задержать обычную смену безопасности в F до старта конкурирующего recovery."""

    def __init__(self) -> None:
        self.effect_started, self.recovery_started = Event(), Event()
        self.original_one, self.original_rows = Queries.one, Queries.rows

    def one(self, repo: Queries, sql: str, **values: Any) -> RowMapping | None:
        if current_thread().name.startswith("recovery-probe") and sql.startswith(
            "SELECT subject_hash FROM rate_subjects"
        ):
            self.recovery_started.set()
        return self.original_one(repo, sql, **values)

    def rows(self, repo: Queries, sql: str, **values: Any) -> list[RowMapping]:
        if current_thread().name.startswith("security-probe") and sql.startswith(
            "SELECT * FROM auth_flows WHERE account_id"
        ):
            self.effect_started.set()
            assert self.recovery_started.wait(timeout=BARRIER_TIMEOUT_SECONDS)
        return self.original_rows(repo, sql, **values)


def change_password(browser: Browser) -> dict[str, Any]:
    return browser.mutate(
        "passwordChange",
        "password_change",
        {
            "current_password": PASSWORD,
            "new_password": "Synthetic serialized phrase 2026",
        },
    )


def test_recovery_start_is_serialized_with_normal_security_change(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy import text

    user, _ = registered(engine)
    recovery = Browser(user.service)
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
    gates = SecurityRecoveryLocks()
    monkeypatch.setattr(Queries, "one", lambda repo, sql, **values: gates.one(repo, sql, **values))
    monkeypatch.setattr(
        Queries, "rows", lambda repo, sql, **values: gates.rows(repo, sql, **values)
    )
    with (
        ThreadPoolExecutor(1, thread_name_prefix="security-probe") as security_pool,
        ThreadPoolExecutor(1, thread_name_prefix="recovery-probe") as recovery_pool,
    ):
        security = security_pool.submit(change_password, user)
        assert gates.effect_started.wait(timeout=BARRIER_TIMEOUT_SECONDS)
        start = recovery_pool.submit(start_another_recovery, recovery)
        assert security.result(timeout=RESULT_TIMEOUT_SECONDS)["state"] == "committed"
        assert start.result(timeout=RESULT_TIMEOUT_SECONDS) == "ok"
    with engine.connect() as db:
        assert (
            db.scalar(text("SELECT state FROM auth_flows WHERE id=:id"), {"id": flow["id"]})
            == "cancelled"
        )
        assert db.scalar(
            text("SELECT security_revision FROM auth_flows WHERE state='code'")
        ) == db.scalar(text("SELECT security_revision FROM accounts"))
