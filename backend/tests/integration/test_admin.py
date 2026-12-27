"""Приёмка админки через HTTP на отдельной синтетической схеме."""

from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import Engine, text
from test_auth import PASSWORD, Browser, code
from test_auth import engine as engine

from peakflow.accounts.report_permission import set_report_quota_exempt
from peakflow.activity.service import Event, record
from peakflow.admin.owner import change_owner, run_command
from peakflow.app import create_app
from peakflow.auth.passwords import password_hash
from peakflow.auth.service import AuthService
from peakflow.config import LOCAL_ORIGIN

pytestmark = [pytest.mark.integration, pytest.mark.allow_hosts(["127.0.0.1"])]
API = "/api/v1"


class AdminBrowser:
    """Два клиента означают независимые cookies, CSRF и операции."""

    def __init__(self, engine: Engine) -> None:
        self.client = TestClient(create_app(engine=engine), base_url=LOCAL_ORIGIN)
        self.probe = self.client.get(API + "/session").json()
        self.headers = {"Origin": LOCAL_ORIGIN, "X-CSRF-Token": self.probe["csrf_token"]}

    def request(self, method: str, path: str, body: Mapping[str, object]) -> Response:
        return cast(
            Response, self.client.request(method, API + path, json=dict(body), headers=self.headers)
        )

    def post(self, path: str, body: Mapping[str, object]) -> Response:
        return self.request("POST", path, body)

    def mutate(
        self, path: str, kind: str, data: Mapping[str, object], method: str = "POST"
    ) -> Response:
        permit = self.post(
            "/operations/permits",
            {"kind": kind, "target_id": None, "expected_account_id": self.probe["profile"]["id"]},
        )
        assert permit.status_code == 200
        return self.request(method, path, {**data, "operation": permit.json()})

    def login(self, email: str) -> Response:
        permit = self.post("/operations/permits", {"kind": "login", "target_id": None})
        response = self.post(
            "/auth/login",
            {
                "email": email,
                "password": PASSWORD,
                "captcha": {"token": "local-success"},
                "operation": permit.json(),
            },
        )
        assert response.status_code == 200
        self.probe = response.json()
        return response

    def overview(self) -> Response:
        return cast(Response, self.client.get(API + "/admin/overview"))


def seed(engine: Engine, address: str) -> UUID:
    """Создать заведомо фиктивный подтверждённый аккаунт."""
    identity = uuid4()
    with engine.begin() as db:
        db.execute(
            text(
                "INSERT INTO accounts(id,email,email_key,password_hash) "
                "VALUES (:id,:email,:email,:hash)"
            ),
            {"id": identity, "email": address, "hash": password_hash(PASSWORD)},
        )
    return identity


def test_role_activation_requires_fresh_explicit_login(engine: Engine) -> None:
    address = "activation@example.invalid"
    identity = seed(engine, address)
    browser, second = AdminBrowser(engine), AdminBrowser(engine)
    browser.login(address)
    second.login(address)
    assert browser.overview().status_code == 403
    now = datetime.now(UTC)
    change_owner(engine, identity, address, True, now)
    assert browser.overview().status_code == 403
    assert browser.login(address).json()["admin_role"] == "owner"
    assert browser.overview().status_code == 200
    assert second.overview().status_code == 403


def test_broadcast_preview_has_no_queue_side_effect(engine: Engine) -> None:
    address = "preview@example.invalid"
    identity = seed(engine, address)
    browser = AdminBrowser(engine)
    draft = {"subject": "Synthetic preview", "body": "Synthetic content", "target_id": None}
    assert browser.post("/admin/mail/preview", draft).status_code == 403
    change_owner(engine, identity, address, True, datetime.now(UTC))
    browser.login(address)
    preview = browser.post("/admin/mail/preview", draft)
    assert preview.status_code == 200
    assert preview.json()["count"] == 1
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM mail_jobs")) == 0


def owner(engine: Engine, address: str = "owner@example.invalid") -> tuple[AdminBrowser, UUID]:
    """Создать владельца через штатную операцию и активировать роль входом."""
    identity = seed(engine, address)
    change_owner(engine, identity, address, True, datetime.now(UTC))
    browser = AdminBrowser(engine)
    assert browser.login(address).json()["admin_role"] == "owner"
    return browser, identity


def test_overview_window_search_order_and_diary_privacy(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    monkeypatch.setattr("peakflow.api.bootstrap.utc_now", lambda: now)
    browser, owner_id = owner(engine)
    middle = seed(engine, "middle@example.invalid")
    older = seed(engine, "older@example.invalid")
    deleted = seed(engine, "deleted@example.invalid")
    with engine.begin() as db:
        db.execute(text("UPDATE accounts SET created_at=:now"), {"now": now})
        db.execute(
            text("UPDATE accounts SET created_at=:boundary,last_login_at=:boundary WHERE id=:id"),
            {"boundary": now - timedelta(days=7), "id": middle},
        )
        db.execute(
            text("UPDATE accounts SET created_at=:old WHERE id=:id"),
            {"old": now - timedelta(days=7, microseconds=1), "id": older},
        )
        db.execute(
            text("UPDATE accounts SET deleted_at=:now WHERE id=:id"), {"now": now, "id": deleted}
        )
        db.execute(
            text(
                "INSERT INTO measurements(id,account_id,measured_on,period,pef,cough,comment) "
                "VALUES (:am,:id,'2026-10-29','am',470,true,'synthetic private marker'),"
                "(:pm,:id,'2026-10-29','pm',480,true,'synthetic private marker')"
            ),
            {"am": uuid4(), "pm": uuid4(), "id": middle},
        )
    browser.login("owner@example.invalid")
    metrics = browser.overview().json()
    assert (metrics["total"], metrics["registrations"], metrics["logins"]) == (3, 2, 2)
    assert metrics["tracking_started_at"]
    for direction, order in (
        ("asc", [middle, owner_id, older]),
        ("desc", [owner_id, middle, older]),
    ):
        result = browser.post("/admin/users", {"sort": "last_login_at", "direction": direction})
        assert [row["id"] for row in result.json()["users"]] == list(map(str, order))
    for needle in ["DdlE", str(middle), str(middle).upper()]:
        result = browser.post("/admin/users", {"search": needle})
        [account] = result.json()["users"]
        assert account["email_verified"] and account["measurements"] == 2
        assert set(account) == {
            "id",
            "email",
            "email_verified",
            "created_at",
            "last_login_at",
            "activity_at",
            "measurements",
            "measurements_added",
            "role",
        }
        assert "synthetic private marker" not in result.text
    assert browser.post("/admin/users", {"search": str(middle)[:8]}).json()["users"] == []
    result = browser.post("/admin/users", {"sort": "measurements", "direction": "desc"})
    assert result.json()["users"][0]["id"] == str(middle)
    assert browser.client.get(f"{API}/admin/users/{deleted}").status_code == 404


def test_user_role_order_and_pdf_exemption_filter(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("peakflow.admin.read.PAGE_SIZE", 2)
    browser, boss = owner(engine, "list-owner@example.invalid")
    admin_email = "list-admin@example.invalid"
    admin = seed(engine, admin_email)
    user = seed(engine, "list-user@example.invalid")
    ordinary = seed(engine, "list-ordinary@example.invalid")
    deleted = seed(engine, "list-deleted@example.invalid")
    role = {"email": admin_email, "role": "admin", "current_password": PASSWORD}
    assert browser.request("PUT", f"/admin/users/{admin}/role", role).status_code == 200
    for identity in (boss, admin, user, deleted):
        set_report_quota_exempt(engine, identity, True)
    with engine.begin() as db:
        db.execute(text("UPDATE accounts SET deleted_at=now() WHERE id=:id"), {"id": deleted})

    for direction, first, second in (
        ("desc", [(boss, "owner"), (admin, "admin")], [(user, "user")]),
        ("asc", [(user, "user"), (admin, "admin")], [(boss, "owner")]),
    ):
        query = {"sort": "role", "direction": direction, "quota_exempt_only": True}
        for page, expected in ((1, first), (2, second)):
            response = browser.post("/admin/users", {**query, "search": "LIST-", "page": page})
            assert response.status_code == 200
            payload = response.json()
            assert [(row["id"], row["role"]) for row in payload["users"]] == [
                (str(identity), role_name) for identity, role_name in expected
            ]
            assert payload["has_next"] is (page == 1)

    query = {"search": str(ordinary), "quota_exempt_only": True}
    assert browser.post("/admin/users", query).json()["users"] == []
    assert browser.post("/admin/users", {**query, "quota_exempt_only": False}).json()["users"][0][
        "id"
    ] == str(ordinary)
    reader = AdminBrowser(engine)
    assert reader.login(admin_email).json()["admin_role"] == "admin"
    response = reader.post("/admin/users", {"sort": "role", "quota_exempt_only": True})
    assert response.status_code == 200
    assert browser.post("/admin/users", {"sort": "role desc"}).status_code == 422


def test_registration_and_automatic_session_cannot_activate_role(engine: Engine) -> None:
    browser = Browser(AuthService(engine))
    browser.call("session")
    flow = browser.start("automatic@example.invalid")
    browser.mutate(
        "verify",
        "flow_verify",
        {"recipient": "primary", "code": code(engine, flow["id"])},
        flow["id"],
    )
    identity = UUID(browser.call("account")["id"])
    change_owner(engine, identity, "automatic@example.invalid", True, browser.now)
    browser.mutate(
        "passwordChange",
        "password_change",
        {"current_password": PASSWORD, "new_password": "Changed synthetic phrase 2026"},
    )
    assert browser.call("session")["admin_role"] is None
    with engine.connect() as db:
        assert db.scalar(text("SELECT last_login_at FROM accounts")) is None


def test_direct_requests_target_binding_and_role_revocation(engine: Engine) -> None:
    admin, _ = owner(engine)
    email = "worker@example.invalid"
    worker = seed(engine, email)
    victim = seed(engine, "victim@example.invalid")
    ordinary, second = AdminBrowser(engine), AdminBrowser(engine)
    ordinary.login(email)
    second.login(email)
    path = f"/admin/users/{worker}"
    action = {"email": email, "role": "admin", "current_password": PASSWORD}
    assert ordinary.post("/admin/users", {}).status_code == 403
    assert ordinary.post("/admin/journal", {}).status_code == 403
    assert ordinary.client.get(API + path).status_code == 403
    assert ordinary.client.get(f"{API}/admin/mail/{uuid4()}").status_code == 403
    assert ordinary.request("PUT", path + "/role", action).status_code == 403
    quota = {"email": email, "enabled": True}
    assert ordinary.request("PUT", path + "/pdf-quota", quota).status_code == 403
    assert ordinary.request("PUT", "/account", {"role": "owner"}).status_code == 404
    assert (
        ordinary.mutate(
            "/account",
            "profile_update",
            {"name": "Synthetic", "expected_revision": 1, "role": "owner"},
            "PATCH",
        ).status_code
        == 422
    )
    assert admin.request("PUT", path + "/role", {**action, "role": "owner"}).status_code == 422
    assert (
        admin.request("PUT", f"/admin/users/{victim}/role", action).json()["code"]
        == "admin_target_changed"
    )
    wrong = admin.request(
        "PUT", path + "/role", {**action, "current_password": "Wrong synthetic phrase 2026"}
    )
    assert wrong.json()["code"] == "credentials_invalid"
    assert admin.client.get(API + path).json()["role"] == "user"
    assert admin.request("PUT", path + "/role", action).status_code == 200
    assert ordinary.overview().status_code == 403 and second.overview().status_code == 403
    assert ordinary.login(email).json()["admin_role"] == "admin"
    assert second.login(email).json()["admin_role"] == "admin"
    assert (
        ordinary.request(
            "PUT",
            f"/admin/users/{victim}/role",
            {
                **action,
                "email": "victim@example.invalid",
            },
        ).status_code
        == 403
    )
    assert ordinary.request("PUT", path + "/pdf-quota", quota).status_code == 200
    assert ordinary.client.get(API + path).json()["report_quota_exempt"]
    set_report_quota_exempt(engine, worker, False)
    assert not ordinary.client.get(API + path).json()["report_quota_exempt"]
    for reader in [admin, ordinary]:
        entries = reader.post("/admin/journal", {}).json()["entries"]
        changes = [entry for entry in entries if entry["kind"] == "pdf_quota"]
        assert [(entry["source"], entry["pdf_exempt"]) for entry in changes] == [
            ("terminal", False),
            ("admin", True),
        ]
        assert changes[0]["actor_id"] is None and changes[1]["actor_id"] == str(worker)
    assert admin.request("PUT", path + "/role", {**action, "role": "user"}).status_code == 200
    assert ordinary.overview().status_code == 403 and second.overview().status_code == 403
    assert admin.request("PUT", path + "/role", action).status_code == 200
    assert ordinary.overview().status_code == 403 and second.overview().status_code == 403


def revoke(engine: Engine, identity: UUID, address: str) -> str:
    """Свести ожидаемый результат конкурентной команды к безопасному коду."""
    try:
        change_owner(engine, identity, address, False, datetime.now(UTC))
        return "revoked"
    except ValueError as error:
        return str(error)


def test_owner_command_confirmation_and_concurrent_last_owner(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, first = owner(engine)
    second_address = "second-owner@example.invalid"
    second = seed(engine, second_address)
    # Оператор подтверждает карточку реальной командой, подключённой только к схеме теста.
    monkeypatch.setattr("peakflow.admin.owner.create_engine", lambda *args, **kwargs: engine)
    monkeypatch.setattr("sys.argv", ["owner-grant", second_address])
    monkeypatch.setattr("builtins.input", lambda _: "no")
    run_command(True)
    assert second_address in capsys.readouterr().out
    with engine.connect() as db:
        assert db.scalar(text("SELECT role FROM accounts WHERE id=:id"), {"id": second}) == "user"
    monkeypatch.setattr("builtins.input", lambda _: "YES")
    run_command(True)
    assert str(second) in capsys.readouterr().out
    with pytest.raises(ValueError, match="owner_target_changed"):
        change_owner(engine, second, "other@example.invalid", False, datetime.now(UTC))
    with ThreadPoolExecutor(max_workers=2) as pool:
        left = pool.submit(revoke, engine, first, "owner@example.invalid")
        right = pool.submit(revoke, engine, second, second_address)
        assert sorted([left.result(), right.result()]) == ["last_owner", "revoked"]
    with engine.connect() as db:
        assert sorted(db.scalars(text("SELECT role FROM accounts"))) == ["owner", "user"]


def test_competing_delete_and_promotion_serialize(engine: Engine) -> None:
    browser, _ = owner(engine)
    email = "race@example.invalid"
    target = seed(engine, email)
    path = f"/admin/users/{target}"
    shared = {"email": email, "current_password": PASSWORD}
    with ThreadPoolExecutor(max_workers=2) as pool:
        removal = pool.submit(browser.request, "DELETE", path, {**shared, "confirmed": True})
        promotion = pool.submit(browser.request, "PUT", path + "/role", {**shared, "role": "admin"})
        removed, promoted = removal.result(), promotion.result()
    assert sorted([removed.status_code, promoted.status_code]) == [200, 409]
    with engine.connect() as db:
        row = db.execute(
            text("SELECT role,deleted_at FROM accounts WHERE id=:id"), {"id": target}
        ).one()
        assert (row.role == "admin") == (row.deleted_at is None)


def test_activity_windows_and_period_validation(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    monkeypatch.setattr("peakflow.api.bootstrap.utc_now", lambda: now)
    browser, boss = owner(engine)
    users = [seed(engine, f"activity-{index}@example.invalid") for index in range(5)]
    for event in (
        Event(users[0], "measurement_create", uuid4(), now - timedelta(days=7)),
        Event(users[1], "measurement_update", uuid4(), now - timedelta(days=7)),
        Event(users[2], "measurement_delete", uuid4(), now - timedelta(days=7)),
        Event(users[3], "report_ready", uuid4(), now - timedelta(days=7)),
    ):
        record(engine, event)
    record(engine, Event(users[0], "measurement_create", uuid4(), now - timedelta(days=30)))
    record(engine, Event(users[1], "measurement_update", uuid4(), now))
    record(
        engine,
        Event(users[4], "report_ready", uuid4(), now - timedelta(days=30, microseconds=1)),
    )
    undone = Event(users[4], "measurement_delete", uuid4(), now)
    record(engine, undone)
    record(engine, undone, cancelled=True)
    with engine.begin() as db:
        db.execute(
            text("UPDATE accounts SET created_at=:now WHERE id<>:boss"),
            {"now": now - timedelta(days=30), "boss": boss},
        )
        db.execute(
            text("UPDATE accounts SET created_at=:now WHERE id=:boss"),
            {
                "now": now,
                "boss": boss,
            },
        )
    for days, registrations, added in ((7, 1, 1), (30, 6, 2)):
        params = {"period_days": days}
        overview = browser.client.get(API + "/admin/overview", params=params).json()
        listing = browser.post("/admin/users", {**params, "search": str(users[0])}).json()
        card = browser.client.get(f"{API}/admin/users/{users[0]}", params=params).json()
        assert overview["active_users"] == 4
        assert overview["registrations"] == registrations
        assert listing["users"][0]["measurements_added"] == card["measurements_added"] == added
        assert (
            card["measurements_updated"]
            == card["measurements_deleted"]
            == card["reports_ready"]
            == 0
        )
        oldest = browser.client.get(f"{API}/admin/users/{users[4]}", params=params).json()
        assert oldest["reports_ready"] == oldest["measurements_deleted"] == 0
        assert datetime.fromisoformat(oldest["activity_at"]) == now - timedelta(
            days=30, microseconds=1
        )
    assert browser.overview().json()["registrations"] == 1
    assert browser.client.get(f"{API}/admin/users/{boss}").json()["activity_at"] is None
    assert browser.client.get(API + "/admin/overview?period_days=8").status_code == 422
    assert browser.client.get(f"{API}/admin/users/{boss}?period_days=8").status_code == 422
    assert browser.post("/admin/users", {"period_days": 8}).status_code == 422
    ordinary = AdminBrowser(engine)
    ordinary.login("activity-0@example.invalid")
    assert ordinary.client.get(API + "/admin/overview?period_days=30").status_code == 403
    assert ordinary.client.get(f"{API}/admin/users/{users[0]}?period_days=30").status_code == 403
    assert ordinary.post("/admin/users", {"period_days": 30}).status_code == 403


def test_activity_order_is_stable_through_pagination(engine: Engine) -> None:
    browser, _ = owner(engine)
    now = datetime.now(UTC)
    identities = [UUID(int=index) for index in range(1, 31)]
    with engine.begin() as db:
        db.execute(
            text("""
                INSERT INTO accounts
                    (id,email,email_key,password_hash,created_at,report_quota_exempt)
                VALUES (:id,:email,:email,'synthetic-not-a-password-hash',:created,:exempt)
            """),
            [
                {
                    "id": identity,
                    "email": f"ordered-{index}@example.invalid",
                    "created": now - timedelta(hours=30 - index),
                    "exempt": index != 1,
                }
                for index, identity in enumerate(identities, 1)
            ],
        )
    first, second, third = identities[1:4]
    for identity, at in (
        (first, now - timedelta(days=1)),
        (second, now - timedelta(days=2)),
        (third, now - timedelta(days=2)),
        (third, now - timedelta(days=3)),
    ):
        record(engine, Event(identity, "measurement_create", uuid4(), at))
    rest = identities[4:]
    for sort, direction, expected in (
        ("activity_at", "asc", [second, third, first, *rest]),
        ("activity_at", "desc", [first, second, third, *rest]),
        ("measurements_added", "asc", [*rest, first, second, third]),
        ("measurements_added", "desc", [third, first, second, *rest]),
        ("created_at", "desc", list(reversed(identities[1:]))),
    ):
        ids: list[str] = []
        for page in (1, 2):
            result = browser.post(
                "/admin/users",
                {
                    "search": "ORDERED-",
                    "sort": sort,
                    "direction": direction,
                    "quota_exempt_only": True,
                    "page": page,
                },
            ).json()
            assert result["has_next"] is (page == 1)
            ids.extend(row["id"] for row in result["users"])
        assert ids == [str(identity) for identity in expected]
