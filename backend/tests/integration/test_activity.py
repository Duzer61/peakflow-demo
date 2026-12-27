"""Прикладные операции и журнал активности на отдельной PostgreSQL."""

from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text
from test_auth import registered
from test_diary import create, measurement
from test_diary import engine as engine
from test_reports import call, request

from peakflow.activity.service import record
from peakflow.errors import Rejected
from peakflow.reports.storage import Storage
from peakflow.reports.worker import Worker

pytestmark = [pytest.mark.integration, pytest.mark.allow_hosts(["127.0.0.1"])]


def test_actions_follow_committed_versions_without_replay(engine: Engine) -> None:
    b, _ = registered(engine)
    created = b.mutate(
        "measurementCreate",
        "measurement_create",
        {"measurement": measurement("2026-09-01")},
    )
    identity = created["resource_id"]
    b.now += timedelta(seconds=1)
    values = {
        "measurement": measurement("2026-09-01"),
        "expected_revision": 1,
        "operation": b.permit("measurement_update", identity),
    }
    updated = b.call("measurementUpdate", values, identity)
    assert b.call("measurementUpdate", values, identity) == updated
    b.now += timedelta(seconds=1)
    b.mutate(
        "measurementUpdate",
        "measurement_update",
        {"measurement": values["measurement"], "expected_revision": 2},
        identity,
    )
    b.now += timedelta(seconds=1)
    b.mutate(
        "measurementCreate",
        "measurement_create",
        {"measurement": {**measurement(period="pm"), "symptoms": {}, "comment": ""}},
    )
    with engine.connect() as db:
        rows = db.execute(
            text("SELECT kind, occurred_at FROM activity_events ORDER BY occurred_at")
        ).all()
    assert rows == [
        ("measurement_create", b.now - timedelta(seconds=3)),
        ("measurement_update", b.now - timedelta(seconds=2)),
        ("measurement_update", b.now - timedelta(seconds=1)),
        ("measurement_create", b.now),
    ]


@pytest.mark.parametrize("delayed", [False, True])
def test_undo_cancels_only_its_deletion(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, delayed: bool
) -> None:
    b, _ = registered(engine)
    created = create(b)
    owner = b.call("session")["profile"]["id"]
    b.now += timedelta(seconds=1)
    deferred = Mock()
    with monkeypatch.context() as delay:
        if delayed:
            delay.setattr("peakflow.diary.service.record", deferred)
        removed = b.mutate(
            "measurementDelete",
            "measurement_delete",
            {"expected_revision": 1},
            created["resource_id"],
        )
    b.now += timedelta(seconds=1)
    create(b, period="pm")
    latest = b.now
    b.now += timedelta(seconds=1)
    restored = b.mutate(
        "measurementCreate",
        "measurement_create",
        {"measurement": measurement(), "undo_deletion_id": removed["operation_id"]},
    )
    if delayed:
        deferred.assert_called_once()
        record(engine, deferred.call_args.args[1])
    assert restored["resource_id"] != created["resource_id"]
    with engine.connect() as db:
        assert (
            db.scalar(text("SELECT activity_at FROM accounts WHERE id=:id"), {"id": owner})
            == latest
        )
        rows = db.execute(
            text("SELECT kind, cancelled FROM activity_events ORDER BY occurred_at")
        ).all()
    assert rows == [
        ("measurement_create", False),
        ("measurement_delete", True),
        ("measurement_create", False),
    ]


def test_statistics_failure_preserves_saved_measurement_and_ready_pdf(
    engine: Engine, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    b, _ = registered(engine)
    with engine.begin() as db:
        if db.scalar(text("SELECT to_regclass('activity_events')")) is not None:
            db.execute(
                text("""
                CREATE FUNCTION reject_activity() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN
                    RAISE EXCEPTION 'synthetic statistics failure';
                END;
                $$;
                CREATE TRIGGER reject_activity BEFORE INSERT ON activity_events
                    FOR EACH ROW EXECUTE FUNCTION reject_activity();
            """)
            )
    created = create(b)
    assert b.call("measurement", target=created["resource_id"])["measurement"]["pef"] == 480
    accepted = call(b, "reportCreate", request(b))
    storage = Storage(tmp_path)
    Worker(engine, storage, lambda: b.now).run(UUID(accepted["id"]))
    assert call(b, "report", target=accepted["id"])["state"] == "ready"
    with engine.connect() as db:
        file_key = db.scalar(text("SELECT file_key FROM report_jobs"))
    with storage.open(UUID(accepted["id"]), file_key) as pdf:
        assert pdf.read(5) == b"%PDF-"
    assert [record.message for record in caplog.records].count("activity_write_failed") == 2


@pytest.mark.parametrize("history", ["retained", "archived", "empty"])
def test_undo_restores_last_activity_from_retained_or_archived_history(
    engine: Engine, history: str
) -> None:
    from peakflow.activity.maintenance import cleanup
    from peakflow.activity.service import Event

    b, _ = registered(engine)
    created = create(b)
    owner = UUID(b.call("session")["profile"]["id"])
    latest = b.now - timedelta(days=31 if history == "archived" else 1)
    with engine.begin() as db:
        db.execute(text("DELETE FROM activity_events"))
        db.execute(text("UPDATE accounts SET activity_at=NULL"))
    if history != "empty":
        record(engine, Event(owner, "measurement_update", uuid4(), latest))
    if history == "archived":
        cleanup(engine, b.now)
    removed = b.mutate(
        "measurementDelete", "measurement_delete", {"expected_revision": 1}, created["resource_id"]
    )
    with engine.connect() as db:
        assert db.scalar(text("SELECT activity_at FROM accounts")) == b.now
        assert db.scalar(text("SELECT count(*) FROM activity_events WHERE NOT cancelled")) >= 1

    b.now += timedelta(seconds=1)
    restored = {"measurement": measurement(), "undo_deletion_id": removed["operation_id"]}
    # Конфликт слота откатывает и отметку об использовании исходного подтверждения.
    occupied = create(b)
    with pytest.raises(Rejected, match="measurement_slot_occupied"):
        b.mutate("measurementCreate", "measurement_create", restored)
    with engine.begin() as db:
        db.execute(text("DELETE FROM measurements WHERE id=:id"), {"id": occupied["resource_id"]})
        db.execute(
            text("DELETE FROM activity_events WHERE operation_id=:id"),
            {"id": occupied["operation_id"]},
        )
    permit = b.permit("measurement_create")
    data = {**restored, "operation": permit}
    assert b.call("measurementCreate", data) == b.call("measurementCreate", data)
    record(
        engine,
        Event(
            owner, "measurement_delete", UUID(removed["operation_id"]), b.now - timedelta(seconds=1)
        ),
    )
    with engine.connect() as db:
        assert db.scalar(text("SELECT activity_at FROM accounts")) == (
            None if history == "empty" else latest
        )
        assert (
            db.scalar(
                text(
                    "SELECT count(*) FROM activity_events "
                    "WHERE kind='measurement_delete' AND NOT cancelled"
                )
            )
            == 0
        )
    with pytest.raises(Rejected, match="operation_unknown"):
        b.mutate("measurementCreate", "measurement_create", restored)


def test_late_activity_cannot_reappear_after_account_deletion(engine: Engine) -> None:
    from sqlalchemy.orm import Session

    from peakflow.accounts.deletion import delete
    from peakflow.activity.service import Event
    from peakflow.db.queries import Queries

    b, _ = registered(engine)
    create(b)
    owner = UUID(b.call("session")["profile"]["id"])
    with Session(engine) as session, session.begin():
        q = Queries(session)
        q.execute(
            "UPDATE accounts SET archived_activity_at=:then WHERE id=:id", then=b.now, id=owner
        )
        delete(q, owner, b.now)
    record(engine, Event(owner, "report_ready", uuid4(), b.now))
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM activity_events")) == 0
        assert db.execute(text("SELECT activity_at, archived_activity_at FROM accounts")).one() == (
            None,
            None,
        )


def test_daily_cleanup_batches_archive_cancel_exclusion_and_rollback(engine: Engine) -> None:
    from sqlalchemy.exc import DBAPIError

    from peakflow.activity.maintenance import cleanup

    b, _ = registered(engine)
    owner = b.call("session")["profile"]["id"]
    start = b.now - timedelta(days=31)
    with engine.begin() as db:
        db.execute(
            text("""
                INSERT INTO activity_events (account_id, kind, operation_id, occurred_at, cancelled)
                SELECT :owner, 'measurement_delete', gen_random_uuid(),
                    CAST(:start AS timestamptz) + i * interval '1 second', i % 2 = 0
                FROM generate_series(1, 1200) i;
            """),
            {"owner": owner, "start": start},
        )
        db.execute(
            text("""
            CREATE FUNCTION reject_prune() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'synthetic cleanup rollback';
            END;
            $$;
            CREATE TRIGGER reject_prune BEFORE UPDATE OF archived_activity_at ON accounts
                FOR EACH ROW EXECUTE FUNCTION reject_prune();
        """)
        )
    with pytest.raises(DBAPIError, match="synthetic cleanup rollback"):
        cleanup(engine, b.now)
    assert_activity_archive(engine, 1200, None)
    with engine.begin() as db:
        db.execute(text("DROP TRIGGER reject_prune ON accounts"))
    for seconds, remaining, latest in ((5, 700, 499), (10, 200, 999), (15, 0, 1199)):
        cleanup(engine, b.now + timedelta(seconds=seconds))
        assert_activity_archive(engine, remaining, start + timedelta(seconds=latest))
    with engine.begin() as db:
        db.execute(
            text(
                "INSERT INTO activity_events (account_id,kind,operation_id,occurred_at,cancelled) "
                "VALUES (:id,'measurement_delete',gen_random_uuid(),:at,true)"
            ),
            {"id": owner, "at": start},
        )
    cleanup(engine, b.now + timedelta(hours=23))
    assert_activity_archive(engine, 1, start + timedelta(seconds=1199))
    cleanup(engine, b.now + timedelta(days=1, seconds=5))
    assert_activity_archive(engine, 0, start + timedelta(seconds=1199))


def assert_activity_archive(engine: Engine, remaining: int, latest: datetime | None) -> None:
    """Сверить физический остаток порции и учтённую дату после коммита или отката."""
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM activity_events")) == remaining
        assert db.scalar(text("SELECT archived_activity_at FROM accounts")) == latest
