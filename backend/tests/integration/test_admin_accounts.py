"""Связь админки с прежними протоколами допуска и удаления PDF."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text
from test_admin import API, AdminBrowser, owner, seed
from test_admin_mail import change_address, mailpit_accepts
from test_auth import PASSWORD, Browser, code, registered
from test_auth import engine as engine
from test_diary import create
from test_reports import call, ready_report, request

from peakflow.errors import Rejected
from peakflow.mail.transport import send
from peakflow.mail.worker import Worker
from peakflow.reports.download import FileResponse, download
from peakflow.reports.maintenance import cleanup
from peakflow.reports.storage import Storage

pytestmark = [pytest.mark.integration, pytest.mark.allow_hosts(["127.0.0.1"])]


def test_protected_roles_cannot_delete_themselves_or_be_deleted(engine: Engine) -> None:
    boss, boss_id = owner(engine)
    owner_data = {"email": "owner@example.invalid", "current_password": PASSWORD, "confirmed": True}
    assert boss.request("DELETE", f"/admin/users/{boss_id}", owner_data).json()["code"] == (
        "admin_target_protected"
    )
    assert (
        boss.mutate("/account", "account_delete", {"current_password": PASSWORD}, "DELETE").json()[
            "code"
        ]
        == "admin_target_protected"
    )
    email = "protected@example.invalid"
    identity = seed(engine, email)
    target = AdminBrowser(engine)
    target.login(email)
    body = {**owner_data, "email": email}
    assert (
        boss.request(
            "PUT",
            f"/admin/users/{identity}/role",
            {
                "email": email,
                "role": "admin",
                "current_password": PASSWORD,
            },
        ).status_code
        == 200
    )
    # Даже не активированное открытой сессией назначение защищает от удаления.
    assert (
        target.mutate(
            "/account", "account_delete", {"current_password": PASSWORD}, "DELETE"
        ).json()["code"]
        == "admin_target_protected"
    )
    assert boss.request("DELETE", f"/admin/users/{identity}", body).json()["code"] == (
        "admin_target_protected"
    )


def test_admin_removal_uses_existing_pdf_teardown_and_fixed_notice(
    engine: Engine,
    tmp_path: Path,
) -> None:
    user, report = ready_report(engine, tmp_path)
    identity = UUID(user.call("account")["id"])
    queued = call(user, "reportCreate", request(user, name="Another synthetic PDF"))
    address = f"delete-{uuid4()}@example.invalid"
    change_address(engine, identity, address)
    boss, _ = owner(engine)
    path = f"/admin/users/{identity}"
    body = {"email": address, "current_password": PASSWORD, "confirmed": True}
    assert boss.request("DELETE", path, {**body, "confirmed": False}).status_code == 422
    assert (
        boss.request("DELETE", path, {**body, "email": "substitute@example.invalid"}).json()["code"]
        == "admin_target_changed"
    )
    storage = Storage(tmp_path)
    response = download(engine, storage, report, user.cookies, user.now, None, False)
    assert isinstance(response, FileResponse)
    assert boss.request("DELETE", path, body).status_code == 200
    assert boss.client.get(API + path).status_code == 404
    assert not response.transfer.active()
    with pytest.raises(Rejected, match="authentication_required"):
        user.call("account")
    with pytest.raises(Rejected, match="authentication_required"):
        download(engine, storage, report, user.cookies, user.now, None, True)
    with engine.connect() as db:
        assert (
            db.scalar(text("SELECT state FROM report_jobs WHERE id=:id"), {"id": queued["id"]})
            == "cancelled"
        )
        notice = db.scalar(text("SELECT id FROM mail_jobs WHERE admin_operation_id IS NOT NULL"))
    now = datetime.now(UTC)
    cleanup(engine, storage, now)
    with engine.connect() as db:
        assert db.scalar(text("SELECT id FROM accounts WHERE id=:id"), {"id": identity}) == identity
    assert response.transfer.file.read(5) == b"%PDF-"
    response.transfer.close()
    cleanup(engine, storage, now)
    assert not list(tmp_path.glob("*.pdf"))
    with engine.connect() as db:
        assert db.scalar(text("SELECT id FROM accounts WHERE id=:id"), {"id": identity}) is None
        assert db.scalar(text("SELECT account_id FROM backup_account_deletions")) == identity
        assert (
            db.scalar(text("SELECT account_id FROM mail_jobs WHERE id=:id"), {"id": notice}) is None
        )
    Worker(engine, send, lambda: now).run(notice)
    assert mailpit_accepts(
        address,
        "ПикДневник - Аккаунт удалён / PikDnevnik - Account deleted",
        body=(
            "Аккаунт удалён\n\nВаш аккаунт в сервисе «ПикДневник» удалён. "
            "Доступ к дневнику закрыт.\n\n"
            "Account deleted\n\n"
            "Your PikDnevnik account was deleted. You can no longer access your diary."
        ),
    )

    replacement = Browser(user.service)
    replacement.call("session")
    flow = replacement.start(address)
    replacement.mutate(
        "verify",
        "flow_verify",
        {"recipient": "primary", "code": code(engine, flow["id"])},
        flow["id"],
    )
    new_id = replacement.call("account")["id"]
    assert new_id != str(identity)
    new_account = boss.client.get(f"{API}/admin/users/{new_id}").json()
    assert new_account["role"] == "user" and not new_account["report_quota_exempt"]
    assert new_account["measurements"] == 0 and new_account["last_login_at"] is None
    journal = boss.post("/admin/journal", {})
    assert address not in journal.text
    assert any(
        entry["kind"] == "deletion" and entry["target_id"] == str(identity)
        for entry in journal.json()["entries"]
    )


def test_admin_quota_change_applies_to_both_windows_on_next_admission(engine: Engine) -> None:
    user, _ = registered(engine)
    identity = user.call("account")["id"]
    create(user)
    boss, _ = owner(engine)
    path = f"/admin/users/{identity}/pdf-quota"
    email = "person@example.invalid"
    assert boss.request("PUT", path, {"email": email, "enabled": True}).status_code == 200
    for _ in range(7):
        job = call(user, "reportCreate", request(user))
        with engine.begin() as db:
            db.execute(text("DELETE FROM report_jobs WHERE id=:id"), {"id": job["id"]})
    assert boss.request("PUT", path, {"email": email, "enabled": False}).status_code == 200
    with pytest.raises(Rejected, match="report_rate_limited"):
        call(user, "reportCreate", request(user))
    user.now += timedelta(hours=1)
    with pytest.raises(Rejected, match="report_rate_limited"):
        call(user, "reportCreate", request(user))
