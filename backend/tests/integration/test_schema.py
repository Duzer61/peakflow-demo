from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import IntegrityError

from peakflow.config import Settings

pytestmark = [pytest.mark.integration, pytest.mark.allow_hosts(["127.0.0.1"])]
DDL = Path(__file__).parents[2] / "migrations/versions/0001.sql"


@pytest.fixture
def db() -> Iterator[Connection]:
    engine = create_engine(Settings("test").database_url, echo=False, hide_parameters=True)
    name = "stage1_" + uuid4().hex
    with engine.connect() as connection:
        with connection.begin():
            connection.execute(text(f'CREATE SCHEMA "{name}"'))
            connection.execute(text(f'SET LOCAL search_path TO "{name}"'))
            config = Config(str(DDL.parents[2] / "alembic.ini"))
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            yield connection
            # Транзакция fixture откатывается целиком, включая схему и синтетические строки.
            connection.rollback()
    engine.dispose()


def account(db: Connection, email: str = "synthetic@example.invalid") -> str:
    value = str(uuid4())
    db.execute(
        text(
            "INSERT INTO accounts (id, email, email_key, password_hash) "
            "VALUES (:id, :email, :email, 'synthetic-not-a-password-hash')"
        ),
        {"id": value, "email": email},
    )
    return value


def test_schema_contains_all_lifecycle_groups(db: Connection) -> None:
    tables = set(
        db.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()"))
    )
    assert {
        "accounts",
        "measurements",
        "comparison_settings",
        "height_history",
        "personal_history",
        "mode_history",
        "sessions",
        "browser_contexts",
        "auth_flows",
        "auth_codes",
        "rate_subjects",
        "rate_events",
        "operation_receipts",
        "report_jobs",
        "report_snapshots",
        "report_transfers",
        "mail_jobs",
        "mail_payloads",
        "outbox",
        "service_control",
        "captcha_usage",
        "activity_events",
        "activity_cleanup",
        "backup_account_deletions",
        "report_requests",
    } <= tables


def test_active_email_released_only_after_deletion(db: Connection) -> None:
    old = account(db)
    with pytest.raises(IntegrityError), db.begin_nested():
        account(db)
    db.execute(text("UPDATE accounts SET deleted_at = now() WHERE id = :id"), {"id": old})
    new = account(db)
    assert new != old
    db.execute(text("DELETE FROM accounts WHERE id = :id"), {"id": old})
    assert db.scalar(text("SELECT count(*) FROM accounts WHERE id = :id"), {"id": new}) == 1


def test_measurement_slot_unicode_and_integer_bounds(db: Connection) -> None:
    owner = account(db)
    statement = text(
        "INSERT INTO measurements (id, account_id, measured_on, period, pef, comment) "
        "VALUES (:id, :owner, '2026-10-01', :period, :pef, :comment)"
    )
    values = {"id": str(uuid4()), "owner": owner, "period": "am", "pef": 999, "comment": "😀" * 500}
    db.execute(statement, values)
    for overrides in (
        {},
        {"period": "pm", "pef": 0},
        {"period": "pm", "pef": 1000},
        {"period": "pm", "comment": "😀" * 501},
        {"period": "night"},
    ):
        with pytest.raises(IntegrityError), db.begin_nested():
            db.execute(statement, {**values, "id": str(uuid4()), **overrides})
    assert db.scalar(text("SELECT char_length(comment) FROM measurements")) == 500


def test_history_has_one_base_and_unique_dated_transitions(db: Connection) -> None:
    owner = account(db)
    statement = text(
        "INSERT INTO personal_history (id, account_id, effective_on, value) "
        "VALUES (:id, :owner, :day, 600)"
    )
    values = {"id": str(uuid4()), "owner": owner, "day": None}
    db.execute(statement, values)
    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(statement, {**values, "id": str(uuid4())})
    db.execute(statement, {**values, "id": str(uuid4()), "day": "2026-01-01"})
    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(statement, {**values, "id": str(uuid4()), "day": "2026-01-01"})


def test_security_notice_survives_physical_account_deletion(db: Connection) -> None:
    owner = account(db)
    job = str(uuid4())
    db.execute(
        text(
            "INSERT INTO mail_jobs (id, account_id, kind, event_at, send_until) "
            "VALUES (:id, :owner, 'security_notice', now(), now() + interval '1 day')"
        ),
        {"id": job, "owner": owner},
    )
    db.execute(
        text(
            "INSERT INTO mail_payloads (job_id, key_id, ciphertext) "
            "VALUES (:id, 'synthetic-key-id', decode('010203', 'hex'))"
        ),
        {"id": job},
    )
    db.execute(text("DELETE FROM accounts WHERE id = :id"), {"id": owner})
    assert (
        db.scalar(text("SELECT count(*) FROM mail_payloads WHERE job_id = :id"), {"id": job}) == 1
    )
    assert db.scalar(text("SELECT account_id FROM mail_jobs WHERE id = :id"), {"id": job}) is None


def test_one_active_report_and_snapshot_owner(db: Connection) -> None:
    owner, other = account(db), account(db, "other@example.invalid")
    statement = text(
        "INSERT INTO report_jobs (id, account_id, request_digest, parameters) "
        "VALUES (:id, :owner, decode('01', 'hex'), '{}'::jsonb)"
    )
    job = str(uuid4())
    db.execute(statement, {"id": job, "owner": owner})
    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(statement, {"id": str(uuid4()), "owner": owner})
    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(
            text(
                "INSERT INTO report_snapshots "
                "(job_id, account_id, format_version, calculation_version, payload) "
                "VALUES (:id, :owner, 1, 'synthetic-v1', '{}'::jsonb)"
            ),
            {"id": job, "owner": other},
        )


def test_revision_increment_rolls_back_with_change(db: Connection) -> None:
    owner = account(db)
    before = db.scalar(
        text("SELECT measurements_revision FROM accounts WHERE id = :id"), {"id": owner}
    )
    transaction = db.begin_nested()
    db.execute(
        text(
            "UPDATE accounts SET measurements_revision = measurements_revision + 1 WHERE id = :id"
        ),
        {"id": owner},
    )
    transaction.rollback()
    assert (
        db.scalar(text("SELECT measurements_revision FROM accounts WHERE id = :id"), {"id": owner})
        == before
    )


def test_transfer_cannot_borrow_session_from_another_owner(db: Connection) -> None:
    owner, other = account(db), account(db, "other@example.invalid")
    browser, session, job = str(uuid4()), str(uuid4()), str(uuid4())
    db.execute(
        text(
            "INSERT INTO browser_contexts (id, token_hash, csrf_hash, expires_at) "
            "VALUES (:id, decode('01', 'hex'), decode('02', 'hex'), now() + interval '1 day')"
        ),
        {"id": browser},
    )
    db.execute(
        text(
            "INSERT INTO sessions (id, account_id, browser_id, token_hash, security_revision, "
            "authenticated_at, last_activity_at, absolute_expires_at) "
            "VALUES (:id, :other, :browser, decode('03', 'hex'), 1, now(), now(), "
            "now() + interval '90 days')"
        ),
        {"id": session, "other": other, "browser": browser},
    )
    db.execute(
        text(
            "INSERT INTO report_jobs (id, account_id, request_digest, parameters) "
            "VALUES (:id, :owner, decode('04', 'hex'), '{}'::jsonb)"
        ),
        {"id": job, "owner": owner},
    )
    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(
            text(
                "INSERT INTO report_transfers (id, job_id, account_id, session_id, "
                "generation, deadline_at) VALUES (:id, :job, :owner, :session, 1, "
                "now() + interval '10 minutes')"
            ),
            {"id": str(uuid4()), "job": job, "owner": owner, "session": session},
        )


def test_comparison_migration_takes_explicit_day_and_preserves_legacy_data() -> None:
    engine = create_engine(Settings("test").database_url, hide_parameters=True)
    schema = "current_comparison_" + uuid4().hex
    try:
        with engine.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
            conn.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            config = Config(str(DDL.parents[2] / "alembic.ini"))
            config.attributes.update(connection=conn, comparison_cutover_date="2026-11-04")
            command.upgrade(config, "0004")
            owner = account(conn)
            empty = account(conn, "empty@example.invalid")
            conn.execute(
                text(
                    "INSERT INTO comparison_settings (account_id,birth_date,sex) "
                    "VALUES (:owner,'1980-05-15','female')"
                ),
                {"owner": owner},
            )
            conn.execute(
                text(
                    "UPDATE accounts SET comparison_revision=9,measurements_revision=1,"
                    "report_quota_exempt=true WHERE id=:owner"
                ),
                {"owner": owner},
            )
            conn.execute(
                text(
                    "INSERT INTO measurements(id,account_id,measured_on,period,pef) "
                    "VALUES (:id,:owner,'2026-10-29','am',410)"
                ),
                {"id": uuid4(), "owner": owner},
            )
            for table, values in (
                ("height_history", ((None, 160), ("2026-11-04", 162), ("2026-11-05", 170))),
                ("personal_history", ((None, 500), ("2026-11-03", 540), ("2026-11-05", 590))),
                (
                    "mode_history",
                    ((None, "predicted"), ("2026-11-04", "personal"), ("2026-11-05", "predicted")),
                ),
            ):
                conn.execute(
                    text(
                        f"INSERT INTO {table}(id,account_id,effective_on,value) "
                        "VALUES (:id,:owner,:day,:value)"
                    ),
                    [
                        {"id": uuid4(), "owner": owner, "day": day, "value": value}
                        for day, value in values
                    ],
                )
            command.upgrade(config, "head")
            assert conn.execute(
                text(
                    "SELECT mode,height,personal_pef,last_personal_pef,birth_date::text,sex "
                    "FROM comparison_settings WHERE account_id=:owner"
                ),
                {"owner": owner},
            ).one() == ("personal", 162, 540, 540, "1980-05-15", "female")
            assert conn.execute(
                text(
                    "SELECT mode,height,personal_pef,last_personal_pef "
                    "FROM comparison_settings WHERE account_id=:owner"
                ),
                {"owner": empty},
            ).one() == ("none", None, None, None)
            assert conn.execute(
                text(
                    "SELECT comparison_revision,measurements_revision,report_quota_exempt "
                    "FROM accounts WHERE id=:owner"
                ),
                {"owner": owner},
            ).one() == (9, 1, True)
            assert conn.scalar(text("SELECT pef FROM measurements")) == 410
            assert conn.scalar(text("SELECT count(*) FROM comparison_daily_history")) == 0
            for table in ("height_history", "personal_history", "mode_history"):
                assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 3
            conn.rollback()
    finally:
        engine.dispose()
