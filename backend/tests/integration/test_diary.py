from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from test_auth import Browser, registered

from peakflow.auth.service import AuthService
from peakflow.config import Settings
from peakflow.contract import models as m
from peakflow.errors import Rejected

pytestmark = [pytest.mark.integration, pytest.mark.allow_hosts(["127.0.0.1"])]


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


def measurement(day: str = "2026-10-29", period: str = "am", pef: int = 480) -> dict[str, Any]:
    return {
        "date": day,
        "period": period,
        "pef": pef,
        "comment": "Тест 🌿",
        "symptoms": {"cough": True},
        "timezone": "Europe/Moscow",
    }


def settings() -> dict[str, Any]:
    return {
        "birth_date": None,
        "sex": None,
        "height": None,
        "personal_pef": 600,
        "mode": "personal",
    }


def create(b: Browser, **values: Any) -> dict[str, Any]:
    return b.mutate(
        "measurementCreate", "measurement_create", {"measurement": measurement(**values)}
    )


@pytest.mark.parametrize("with_other_account", [False, True])
def test_measurement_permit_requires_intended_account(
    engine: Engine, with_other_account: bool
) -> None:
    b, _ = registered(engine)
    body: dict[str, Any] = {"kind": "measurement_create", "target_id": None}
    if with_other_account:
        body["expected_account_id"] = str(uuid4())
    with pytest.raises(Rejected, match="^account_context_changed$"):
        b.call("permit", body)


def test_common_background_covers_empty_dates_and_neutral_mode(engine: Engine) -> None:
    b, _ = registered(engine)
    query = {"start": "2026-10-26", "end": "2026-10-29", "timezone": "UTC", "detail": "days"}
    result = b.call("overview", query)
    assert result["history"]["days"] == []
    assert result["zone_bands"] == [
        {
            "start": "2026-10-26",
            "end": "2026-10-29",
            "red_upper": None,
            "green_lower": None,
            "unavailable": None,
        }
    ]
    proposed = {"expected_revision": 0, "timezone": "UTC", "settings": settings()}
    preview = b.call("comparisonPreview", proposed)
    b.mutate(
        "comparisonApply",
        "comparison_update",
        {
            **proposed,
            "confirmation": preview["confirmation"],
        },
    )
    result = b.call("overview", query)
    assert result["zone_bands"] == [
        {
            "start": "2026-10-26",
            "end": "2026-10-29",
            "red_upper": 300,
            "green_lower": 480,
            "unavailable": None,
        }
    ]


def test_crud_receipt_rollback_and_new_undo_identity(engine: Engine) -> None:
    b, _ = registered(engine)
    permit = b.permit("measurement_create")
    data = {"measurement": measurement(), "operation": permit}
    result = b.call("measurementCreate", data)
    assert result["measurements_revision"] == 1
    assert result["resource_revision"] == 1
    assert b.call("measurementCreate", data) == result
    identity = result["resource_id"]
    entry = m.HistoryEntry.model_validate(b.call("measurement", target=identity))
    assert entry.measurement.comment == "Тест 🌿"
    with pytest.raises(Rejected, match="measurement_slot_occupied"):
        create(b)
    with pytest.raises(Rejected, match="measurement_revision_conflict"):
        b.mutate(
            "measurementUpdate",
            "measurement_update",
            {"measurement": measurement(pef=500), "expected_revision": 0},
            identity,
        )
    updated = b.mutate(
        "measurementUpdate",
        "measurement_update",
        {"measurement": measurement(period="pm"), "expected_revision": 1},
        identity,
    )
    assert updated["resource_revision"] == 2
    deleted = b.mutate(
        "measurementDelete", "measurement_delete", {"expected_revision": 2}, identity
    )
    assert deleted["measurements_revision"] == 3
    with pytest.raises(Rejected, match="resource_not_found"):
        b.call("measurement", target=identity)
    restored = create(b, period="pm")
    assert restored["resource_id"] != identity
    assert restored["measurements_revision"] == 4


def test_comparison_preview_is_payload_bound_and_server_calculates(engine: Engine) -> None:
    b, _ = registered(engine)
    create(b)
    proposed = {"expected_revision": 0, "timezone": "Europe/Moscow", "settings": settings()}
    preview = b.call("comparisonPreview", proposed)
    assert preview["previous"]["basis"] is None
    assert preview["proposed"]["basis"] == 600
    with pytest.raises(Rejected, match="comparison_confirmation_changed"):
        b.mutate(
            "comparisonApply",
            "comparison_update",
            {
                **proposed,
                "settings": {**settings(), "personal_pef": 650},
                "confirmation": preview["confirmation"],
            },
        )
    result = b.mutate(
        "comparisonApply",
        "comparison_update",
        {**proposed, "confirmation": preview["confirmation"]},
    )
    assert result["comparison_revision"] == 1
    overview = m.Overview.model_validate(
        b.call(
            "overview",
            {
                "start": "2026-10-29",
                "end": "2026-10-29",
                "timezone": "Europe/Moscow",
                "detail": "auto",
            },
        )
    )
    assert overview.history.days[0].am is not None
    assert overview.history.days[0].am.comparison.percent_display == "80%"
    assert overview.statistics.average_pef == 480
    assert overview.statistics.measurement_count == 1


def test_keyset_complete_dates_context_change_and_owner(engine: Engine) -> None:
    b, _ = registered(engine)
    for day in range(1, 18):
        for period in ("am", "pm"):
            create(b, day=f"2026-10-{day:02d}", period=period)
    request = {"start": "2026-10-01", "end": "2026-10-29", "timezone": "UTC", "detail": "auto"}
    overview = b.call("overview", request)
    page = overview["history"]
    assert len(page["days"]) == 14
    assert all(row["am"] and row["pm"] for row in page["days"])
    second = b.call("history", {"cursor": page["next_cursor"]})
    assert [r["date"] for r in second["days"]] == ["2026-10-03", "2026-10-02", "2026-10-01"]
    assert second["next_cursor"] is None
    create(b)
    with pytest.raises(Rejected, match="read_context_changed"):
        b.call("history", {"cursor": page["next_cursor"]})
    other = Browser(AuthService(engine))
    other.call("session")
    with pytest.raises(Rejected, match="authentication_required"):
        other.call("overview", request)
    with pytest.raises(Rejected, match="cursor_invalid"):
        b.call("history", {"cursor": page["next_cursor"] + "x"})


def concurrent_create(b: Browser, permit: dict[str, Any]) -> str:
    try:
        b.call("measurementCreate", {"operation": permit, "measurement": measurement()})
        return "ok"
    except Rejected as error:
        return error.code


def test_concurrent_slot_and_expired_permit_after_receipt_cleanup(engine: Engine) -> None:
    b, _ = registered(engine)
    from test_auth import PASSWORD

    other = Browser(b.service)
    other.call("session")
    other.mutate(
        "login",
        "login",
        {
            "email": "person@example.invalid",
            "password": PASSWORD,
            "captcha": {"token": "local-success"},
        },
    )
    browsers = [b, other]
    permits = [browser.permit("measurement_create") for browser in browsers]
    with ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(concurrent_create, browsers, permits))
    assert sorted(outcomes) == ["measurement_slot_occupied", "ok"]
    b.now += timedelta(hours=3)
    with engine.begin() as db:
        db.execute(text("DELETE FROM operation_receipts"))
    with pytest.raises(Rejected, match="operation_expired"):
        concurrent_create_raise(b, permits[0])
    assert b.call("today", {"timezone": "UTC"})["am"] is not None


def concurrent_create_raise(b: Browser, permit: dict[str, Any]) -> None:
    b.call("measurementCreate", {"operation": permit, "measurement": measurement()})


def test_future_zone_midnight_and_move_conflict_preserve_original(engine: Engine) -> None:
    b, _ = registered(engine)
    # Один UTC-момент даёт разные местные даты, DATE исходника не переносится.
    b.now = b.now.replace(hour=23, minute=30)
    created = create(b)
    future = measurement(day="2026-10-30", period="pm")
    future["timezone"] = "Pacific/Kiritimati"
    b.mutate("measurementCreate", "measurement_create", {"measurement": future})
    assert (
        b.call("today", {"timezone": "Pacific/Kiritimati"})["pm"]["measurement"]["date"]
        == "2026-10-30"
    )
    assert (
        b.call("today", {"timezone": "Pacific/Honolulu"})["am"]["measurement"]["date"]
        == "2026-10-29"
    )
    future["timezone"] = "Pacific/Honolulu"
    with pytest.raises(Rejected, match="measurement_future"):
        b.mutate("measurementCreate", "measurement_create", {"measurement": future})
    with pytest.raises(Rejected, match="measurement_slot_occupied"):
        b.mutate(
            "measurementUpdate",
            "measurement_update",
            {"measurement": {**future, "timezone": "Pacific/Kiritimati"}, "expected_revision": 1},
            created["resource_id"],
        )
    assert (
        b.call("measurement", target=created["resource_id"])["measurement"]["date"] == "2026-10-29"
    )


def test_replay_payload_owner_and_revoked_access(engine: Engine) -> None:
    from test_auth import code

    b, _ = registered(engine)
    permit = b.permit("measurement_create")
    payload = {"operation": permit, "measurement": measurement()}
    result = b.call("measurementCreate", payload)
    with pytest.raises(Rejected, match="operation_payload_changed"):
        b.call("measurementCreate", {**payload, "measurement": measurement(pef=500)})
    other = Browser(AuthService(engine))
    other.call("session")
    flow = other.start("other@example.invalid")
    other.mutate(
        "verify",
        "flow_verify",
        {"recipient": "primary", "code": code(engine, flow["id"])},
        flow["id"],
    )
    with pytest.raises(Rejected, match="resource_not_found"):
        other.call("measurement", target=result["resource_id"])
    overview = b.call(
        "overview",
        {"start": "2026-10-01", "end": "2026-10-29", "timezone": "UTC", "detail": "auto"},
    )
    assert overview["context"]["measurements_revision"] == 1
    with engine.begin() as db:
        db.execute(text("UPDATE sessions SET revoked_at=now()"))
    with pytest.raises(Rejected, match="authentication_required"):
        b.call("measurementCreate", payload)


def test_comparison_history_last_personal_zone_binding_and_receipt(engine: Engine) -> None:
    b, _ = registered(engine)
    original = {**settings(), "birth_date": "1980-10-29", "sex": "male", "height": 178}
    request = {"expected_revision": 0, "timezone": "Europe/Moscow", "settings": original}
    preview = b.call("comparisonPreview", request)
    with pytest.raises(Rejected, match="comparison_confirmation_changed"):
        b.mutate(
            "comparisonApply",
            "comparison_update",
            {
                **request,
                "timezone": "UTC",
                "confirmation": preview["confirmation"],
            },
        )
    result = b.mutate(
        "comparisonApply",
        "comparison_update",
        {
            **request,
            "confirmation": preview["confirmation"],
        },
    )
    assert result["measurements_revision"] == 0
    b.now += timedelta(days=1)
    predicted = {**original, "mode": "predicted", "personal_pef": None}
    changed = {**request, "expected_revision": 1, "settings": predicted}
    preview = b.call("comparisonPreview", changed)
    data = {
        **changed,
        "confirmation": preview["confirmation"],
        "operation": b.permit("comparison_update"),
    }
    result = b.call("comparisonApply", data)
    assert b.call("comparisonApply", data) == result
    with pytest.raises(Rejected, match="comparison_revision_conflict"):
        b.mutate(
            "comparisonApply",
            "comparison_update",
            {
                **changed,
                "confirmation": preview["confirmation"],
            },
        )
    state = b.call("comparison")
    assert state["settings"] == predicted
    assert state["last_personal_pef"] == 600
    with engine.connect() as db:
        rows = db.execute(
            text(
                "SELECT changed_on,mode,personal_pef FROM comparison_daily_history "
                "ORDER BY changed_on"
            )
        ).all()
    assert rows == [
        (b.now.date() - timedelta(days=1), "personal", 600),
        (b.now.date(), "predicted", None),
    ]


def test_snapshot_cannot_mix_concurrent_revision_and_fields(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from peakflow.diary.repository import DiaryRepository

    b, _ = registered(engine)
    created = create(b)
    probe = SnapshotWriter(engine, DiaryRepository.measurements, created["resource_id"])
    monkeypatch.setattr(
        DiaryRepository,
        "measurements",
        lambda repo, start, end: probe.measurements(repo, start, end),
    )
    overview = b.call(
        "overview",
        {"start": "2026-10-29", "end": "2026-10-29", "timezone": "UTC", "detail": "auto"},
    )
    assert overview["context"]["measurements_revision"] == 1
    assert overview["history"]["days"][0]["am"]["measurement"]["pef"] == 480
    assert overview["statistics"]["maximum_pef"] == 480


class SnapshotWriter:
    def __init__(self, engine: Engine, original: Any, identity: str) -> None:
        self.engine, self.original, self.identity = engine, original, identity

    def measurements(self, repo: Any, start: Any, end: Any) -> Any:
        values = self.original(repo, start, end)
        with self.engine.begin() as db:
            db.execute(
                text("UPDATE measurements SET pef=500,revision=revision+1 WHERE id=:id"),
                {"id": self.identity},
            )
            db.execute(text("UPDATE accounts SET measurements_revision=measurements_revision+1"))
        return values


def update_race(b: Browser, identity: str, value: int) -> str:
    try:
        b.mutate(
            "measurementUpdate",
            "measurement_update",
            {"measurement": measurement(pef=value), "expected_revision": 1},
            identity,
        )
        return "ok"
    except Rejected as error:
        return error.code


def test_independent_browsers_cas_and_atomic_rollback(engine: Engine) -> None:
    from test_auth import PASSWORD

    b, _ = registered(engine)
    created = create(b)
    other = Browser(b.service)
    other.call("session")
    other.mutate(
        "login",
        "login",
        {
            "email": "person@example.invalid",
            "password": PASSWORD,
            "captcha": {"token": "local-success"},
        },
    )
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(update_race, b, created["resource_id"], 500)
        second = pool.submit(update_race, other, created["resource_id"], 520)
        outcomes = [first.result(), second.result()]
    assert sorted(outcomes) == ["measurement_revision_conflict", "ok"]
    assert b.call("measurement", target=created["resource_id"])["measurement"]["revision"] == 2
    with engine.connect() as db:
        assert db.scalar(text("SELECT measurements_revision FROM accounts")) == 2
        assert (
            db.scalar(
                text("SELECT count(*) FROM operation_receipts WHERE kind='measurement_update'")
            )
            == 1
        )


class ExpiringClock:
    def __init__(self, initial: Any) -> None:
        self.initial = initial
        self.calls = 0

    def __call__(self) -> Any:
        self.calls += 1
        return self.initial if self.calls == 1 else self.initial + timedelta(hours=2)


def test_deadline_rechecked_after_context_locks(engine: Engine) -> None:
    b, _ = registered(engine)
    permit = b.permit("measurement_create")
    b.service.clock = ExpiringClock(b.now)
    with pytest.raises(Rejected, match="operation_expired"):
        b.call("measurementCreate", {"measurement": measurement(), "operation": permit})
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM measurements")) == 0
        assert db.scalar(text("SELECT measurements_revision FROM accounts")) == 0


def test_payload_without_body_values_and_maximum_projection(engine: Engine) -> None:
    b, _ = registered(engine)
    overview = b.call(
        "overview",
        {"start": "2021-10-30", "end": "2026-10-29", "timezone": "UTC", "detail": "months"},
    )
    m.Overview.model_validate(overview)
    assert overview["statistics"]["average_pef"] is None
    assert overview["statistics"]["coverage"]["sufficient"] is False
    assert overview["history"]["days"] == []
    assert all(p["pef"] is None for p in overview["points"])
    with pytest.raises(Rejected, match="range_invalid"):
        b.call(
            "overview",
            {"start": "2026-10-29", "end": "2026-10-30", "timezone": "UTC", "detail": "auto"},
        )
    with engine.connect() as db:
        assert db.scalar(text("SELECT max(last_activity_at) FROM sessions")) == b.now


def test_real_http_reads_enforce_csrf_and_safe_field_errors(engine: Engine) -> None:
    from fastapi.testclient import TestClient

    from peakflow.app import create_app

    b, _ = registered(engine, now=datetime.now(UTC))
    with TestClient(create_app(engine=engine), base_url="http://127.0.0.1:5173") as client:
        for key, value in b.cookies.items():
            client.cookies.set("pf-local-" + key, value)
        missing = client.post(
            "/api/v1/diary/today",
            json={"timezone": "UTC"},
            headers={"Origin": "http://127.0.0.1:5173"},
        )
        assert missing.status_code == 403
        assert missing.json()["code"] == "csrf_failed"
        headers = {"Origin": "http://127.0.0.1:5173", "X-CSRF-Token": b.csrf}
        good = client.post("/api/v1/diary/today", json={"timezone": "UTC"}, headers=headers)
        assert good.status_code == 200
        assert good.headers["Cache-Control"] == "no-store"
        invalid = client.post(
            "/api/v1/diary/today",
            json={"timezone": "synthetic-private-invalid-zone"},
            headers=headers,
        )
        assert invalid.status_code == 422
        assert "synthetic-private" not in invalid.text
        assert invalid.json()["errors"] == [{"field": "timezone", "code": "validation_failed"}]
        assert client.get("/api/v1/measurements/not-a-uuid").status_code == 404


def test_projection_preserves_half_up_display_and_am_pm(engine: Engine) -> None:
    b, _ = registered(engine)
    create(b)
    view = b.call(
        "overview",
        {"start": "2026-10-26", "end": "2026-10-29", "timezone": "UTC", "detail": "days"},
    )
    assert view["statistics"]["coverage_percent"] == 13
    assert view["statistics"]["coverage"]["display"] == "13%"
    assert view["statistics"]["average"]["value"] is None
    assert view["detail"] == "periods"
    assert view["points"][-2]["am"]["pef"] == 480
    assert view["points"][-2]["mean"]["display"] == 480
    assert view["points"][-1]["pm"] is None
    assert view["points"][-1]["mean"]["display"] is None


def test_real_diary_action_updates_idle_once_but_reads_and_replay_do_not(engine: Engine) -> None:
    b, _ = registered(engine)
    permit = b.permit("measurement_create")
    payload = {"operation": permit, "measurement": measurement()}
    b.now += timedelta(minutes=10)
    b.call("measurementCreate", payload)
    activity = b.now
    b.now += timedelta(minutes=10)
    b.call("measurementCreate", payload)
    b.call("today", {"timezone": "UTC"})
    with engine.connect() as db:
        assert db.scalar(text("SELECT max(last_activity_at) FROM sessions")) == activity


class RevokeDuringSnapshot:
    """Отозвать доступ отдельной транзакцией после read_access, до исходников."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.called = False

    def load(self, repo: Any, action: str, data: Any, target: Any, now: Any) -> Any:
        from peakflow.diary.snapshot import load

        assert not self.called
        self.called = True
        with self.engine.begin() as db:
            db.execute(text("UPDATE accounts SET security_revision=security_revision+1"))
            db.execute(text("UPDATE measurements SET pef=900"))
        return load(repo, action, data, target, now)


def test_access_and_source_rows_share_read_only_snapshot(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    b, _ = registered(engine)
    create(b)
    revoke = RevokeDuringSnapshot(engine)
    monkeypatch.setattr("peakflow.diary.service.load", revoke.load)
    result = b.call("today", {"timezone": "UTC"})
    assert result["am"]["measurement"]["pef"] == 480
    with pytest.raises(Rejected, match="authentication_required"):
        b.call("today", {"timezone": "UTC"})


def test_overview_reports_earlier_measurements_for_owner_and_refreshes_after_delete(
    engine: Engine,
) -> None:
    b, _ = registered(engine)
    request = {"start": "2026-10-01", "end": "2026-10-29", "timezone": "UTC", "detail": "days"}
    assert b.call("overview", request)["has_earlier_measurements"] is False
    from test_auth import code

    other = Browser(AuthService(engine))
    other.call("session")
    flow = other.start("other-navigation@example.invalid")
    other.mutate(
        "verify",
        "flow_verify",
        {"recipient": "primary", "code": code(engine, flow["id"])},
        flow["id"],
    )
    create(other, day="2020-01-01")
    assert b.call("overview", request)["has_earlier_measurements"] is False
    old = create(b, day="2020-01-01")
    result = b.call("overview", request)
    assert result["has_earlier_measurements"] is True
    assert result["history"]["days"] == []
    b.mutate(
        "measurementDelete",
        "measurement_delete",
        {"expected_revision": 1},
        target=old["resource_id"],
    )
    assert b.call("overview", request)["has_earlier_measurements"] is False


def test_comment_normalization_persists_and_replays_original_payload(engine: Engine) -> None:
    b, _ = registered(engine)
    permit = b.permit("measurement_create")
    source = {**measurement(), "comment": "\n\nПервый\n\n \t\nВторой\n"}
    payload = {"measurement": source, "operation": permit}
    result = b.call("measurementCreate", payload)
    identity = result["resource_id"]
    canonical = {**source, "comment": "Первый\n\nВторой"}
    assert b.call("measurement", target=identity)["measurement"]["comment"] == canonical["comment"]
    # Новая норма сохранения не меняет прежний digest/контракт receipt.
    with pytest.raises(Rejected, match="operation_payload_changed"):
        b.call("measurementCreate", {"measurement": canonical, "operation": permit})
    assert b.call("measurementCreate", payload) == result
    b.mutate(
        "measurementUpdate",
        "measurement_update",
        {"measurement": {**source, "comment": "\n \t\n"}, "expected_revision": 1},
        identity,
    )
    assert b.call("measurement", target=identity)["measurement"]["comment"] == ""
    # Эмулируем историческую запись: обычное чтение не меняет ни текст, ни БД.
    legacy = "\n" * 499 + "Z"
    with engine.begin() as db:
        db.execute(
            text("UPDATE measurements SET comment=:comment WHERE id=:id"),
            {"comment": legacy, "id": identity},
        )
    assert b.call("measurement", target=identity)["measurement"]["comment"] == legacy
    with engine.connect() as db:
        assert (
            db.execute(
                text("SELECT comment FROM measurements WHERE id=:id"), {"id": identity}
            ).scalar_one()
            == legacy
        )


def test_current_basis_matches_historical_diary_and_new_pdf(engine: Engine, tmp_path: Path) -> None:
    import subprocess
    from uuid import UUID

    from peakflow.contract.reports import ReportParameters
    from peakflow.reports.renderer import render
    from peakflow.reports.snapshot import build

    b, _ = registered(engine)
    create(b, day="2026-10-22", pef=410)
    for revision, pef in enumerate((500, 540)):
        proposed = {
            "expected_revision": revision,
            "timezone": "Europe/Moscow",
            "settings": {
                "birth_date": None,
                "sex": None,
                "height": None,
                "personal_pef": pef,
                "mode": "personal",
            },
        }
        preview = b.call("comparisonPreview", proposed)
        b.mutate(
            "comparisonApply",
            "comparison_update",
            {
                **proposed,
                "confirmation": preview["confirmation"],
            },
        )
    period = {"start": "2026-10-01", "end": "2026-10-29", "timezone": "Europe/Moscow"}
    overview = b.call("overview", {**period, "detail": "days"})
    entry = overview["history"]["days"][0]["am"]["comparison"]
    assert (entry["basis"], entry["zone"], entry["percent_display"]) == (540, "yellow", "76%")
    assert len(overview["zone_bands"]) == 1
    assert overview["comparison"]["basis"] == 540
    with engine.connect() as db:
        owner = db.scalar(text("SELECT id FROM accounts"))
        assert isinstance(owner, UUID)
        assert db.execute(
            text(
                "SELECT changed_on, personal_pef FROM comparison_daily_history "
                "WHERE account_id=:owner"
            ),
            {"owner": owner},
        ).one() == (b.now.date(), 540)
    parameters = ReportParameters.model_validate(
        {
            "range": period,
            "detail": "days",
            "language": "ru",
            "name": None,
        }
    )
    report = build(engine, owner, parameters, b.now)
    pdf_entry = report.calculated.entries[0].comparison
    assert (pdf_entry.basis, pdf_entry.zone, pdf_entry.percent_display) == (540, "yellow", "76%")
    assert report.context.basis_id == overview["context"]["basis_id"]
    assert report.format_version == 2 and report.settings is None
    output = tmp_path / "current.pdf"
    render(report, output)
    body = subprocess.check_output(["pdftotext", "-layout", str(output), "-"], text=True)
    lines = body.splitlines()
    row = next(i for i, line in enumerate(lines) if "22.10.2026" in line and "410" in line)
    assert "76%" in lines[row] and "Жёлтая" in lines[row + 1]
    assert "Лучшая личная ПСВ, заданная пользователем - 540 л/мин." in body
    assert "Дата рождения" not in body and "500 л/мин" not in body


def test_local_birthday_invalidates_cursor_without_changing_revision(engine: Engine) -> None:
    b, _ = registered(engine)
    for offset in range(15):
        create(b, day=(b.now.date() - timedelta(days=offset)).isoformat())
    request = {
        "expected_revision": 0,
        "timezone": "Europe/Moscow",
        "settings": {
            "mode": "predicted",
            "height": 178,
            "sex": "male",
            "birth_date": "2008-10-30",
            "personal_pef": None,
        },
    }
    review = b.call("comparisonPreview", request)
    assert review["proposed"]["unavailable"] == "age_outside_method"
    b.mutate(
        "comparisonApply",
        "comparison_update",
        {
            **request,
            "confirmation": review["confirmation"],
        },
    )
    period = {
        "start": "2026-10-10",
        "end": "2026-10-29",
        "timezone": "Europe/Moscow",
        "detail": "auto",
    }
    before = b.call("overview", period)
    assert before["comparison"]["unavailable"] == "age_outside_method"
    cursor = before["history"]["next_cursor"]
    assert cursor
    b.now += timedelta(hours=9)
    with pytest.raises(Rejected, match="read_context_changed"):
        b.call("history", {"cursor": cursor})
    after = b.call("overview", period)
    today = b.call("today", {"timezone": period["timezone"]})
    item = after["history"]["days"][0]["am"]
    detail = b.call("measurement", {"timezone": period["timezone"]}, str(item["measurement"]["id"]))
    assert after["comparison"]["basis"] is not None
    assert before["context"]["comparison_revision"] == after["context"]["comparison_revision"]
    assert before["context"]["basis_id"] != after["context"]["basis_id"]
    assert after["context"]["basis_id"] == today["basis_id"] == detail["basis_id"]
    assert detail["comparison"] == item["comparison"]
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM comparison_daily_history")) == 1
