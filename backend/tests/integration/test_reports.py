"""Синтетические PDF-задания в отдельных схемах PostgreSQL, без development-данных."""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Thread
from typing import Any, NoReturn
from uuid import UUID

import pytest
from sqlalchemy import Engine, RowMapping, text
from sqlalchemy.exc import OperationalError
from test_auth import Browser, registered
from test_diary import create
from test_diary import engine as engine

from peakflow.db.queries import Queries
from peakflow.errors import Rejected
from peakflow.reports.model import ReportModel
from peakflow.reports.service import ReportService
from peakflow.reports.storage import Storage
from peakflow.reports.worker import Worker

pytestmark = [pytest.mark.integration, pytest.mark.allow_hosts(["127.0.0.1"])]


def parameters() -> dict[str, Any]:
    return {
        "range": {"start": "2026-10-23", "end": "2026-10-29", "timezone": "UTC"},
        "language": "ru",
        "name": "Синтетический отчёт",
        "detail": "periods",
    }


def call(
    b: Browser, action: str, data: dict[str, Any] | None = None, target: str | None = None
) -> dict[str, Any]:
    return ReportService(b.service.engine).handle(
        action,
        data or {},
        target,
        b.cookies,
        b.csrf,
        "http://127.0.0.1:5173",
        "127.0.0.1",
        b.now,
    )[0]


def request(b: Browser, **changes: Any) -> dict[str, Any]:
    return {
        **parameters(),
        **changes,
        "operation": b.permit("report_create"),
    }


def test_atomic_admission_receipt_active_and_owner(engine: Engine) -> None:
    b, _ = registered(engine)
    create(b)
    data = request(b)
    accepted = call(b, "reportCreate", data)
    assert accepted["state"] == "queued"
    assert call(b, "reportCreate", data) == accepted
    assert call(b, "reportCreate", request(b)) == accepted
    assert call(b, "reportCurrent")["id"] == accepted["id"]
    with pytest.raises(Rejected, match="report_active"):
        call(b, "reportCreate", request(b, name="Другой отчёт"))
    with engine.connect() as db:
        for table in ("report_jobs", "report_requests"):
            assert db.scalar(text(f"SELECT count(*) FROM {table}")) == 1
        assert db.scalar(text("SELECT count(*) FROM outbox WHERE report_id IS NOT NULL")) == 1
        assert (
            db.scalar(text("SELECT count(*) FROM operation_receipts WHERE kind='report_create'"))
            == 2
        )
        assert db.scalar(text("SELECT count(*) FROM report_snapshots")) == 0
    b.mutate("logout", "logout")
    with pytest.raises(Rejected, match="authentication_required"):
        call(b, "report", target=accepted["id"])


def test_competing_admissions_share_one_job(engine: Engine) -> None:
    b, _ = registered(engine)
    create(b)
    first, second = request(b), request(b)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(call, b, "reportCreate", first)
        c = pool.submit(call, b, "reportCreate", second)
        assert a.result()["id"] == c.result()["id"]
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM report_requests")) == 1


def test_empty_rejection_and_hour_budget_survives_card_deletion(engine: Engine) -> None:
    b, _ = registered(engine)
    with pytest.raises(Rejected, match="report_empty"):
        call(b, "reportCreate", request(b))
    create(b)
    for _ in range(3):
        accepted = call(b, "reportCreate", request(b))
        with engine.begin() as db:
            db.execute(text("DELETE FROM report_jobs WHERE id=:id"), {"id": accepted["id"]})
    with pytest.raises(Rejected, match="report_rate_limited"):
        call(b, "reportCreate", request(b))
    b.now += timedelta(hours=1)
    assert call(b, "reportCreate", request(b))["state"] == "queued"


def test_snapshot_roundtrip_is_fixed_and_comments_false_are_absent(engine: Engine) -> None:
    from peakflow.contract.reports import ReportParameters
    from peakflow.reports.model import ReportModel
    from peakflow.reports.snapshot import build

    b, _ = registered(engine)
    created = create(b)
    model = build(
        engine,
        UUID(b.call("session")["profile"]["id"]),
        ReportParameters.model_validate(parameters()),
        b.now,
    )
    restored = ReportModel.model_validate_json(model.model_dump_json())
    assert restored == model
    b.mutate(
        "measurementDelete", "measurement_delete", {"expected_revision": 1}, created["resource_id"]
    )
    assert restored.calculated.entries[0].measurement.pef == 480
    assert restored.calculated.entries[0].measurement.comment == "Тест 🌿"
    create(b)
    excluded = build(
        engine,
        UUID(b.call("session")["profile"]["id"]),
        ReportParameters.model_validate({**parameters(), "include_comments": False}),
        b.now,
    )
    assert "Тест" not in excluded.model_dump_json()
    assert len(excluded.calculated.entries) == 1


def test_worker_commits_snapshot_before_render_and_publishes_once(
    engine: Engine, tmp_path: Path
) -> None:
    from peakflow.reports.storage import Storage
    from peakflow.reports.worker import Worker

    b, _ = registered(engine)
    create(b)
    accepted = call(b, "reportCreate", request(b))
    storage = Storage(tmp_path)
    worker = Worker(engine, storage, lambda: b.now)
    worker.run(UUID(accepted["id"]))
    ready = call(b, "report", target=accepted["id"])
    assert ready["state"] == "ready"
    with engine.connect() as db:
        row = db.execute(text("SELECT attempt,file_key FROM report_jobs")).one()
        assert row.attempt == 1
        assert db.scalar(text("SELECT count(*) FROM report_snapshots")) == 1
        key = row.file_key
    with storage.open(UUID(ready["id"]), key) as pdf:
        assert pdf.read(5) == b"%PDF-"
    worker.run(UUID(accepted["id"]))
    assert call(b, "report", target=accepted["id"]) == ready
    worker.run(UUID(int=0))
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM report_jobs")) == 1
        assert db.scalar(text("SELECT render_generation FROM service_control")) == 1
        assert db.execute(
            text("SELECT operation_id, occurred_at FROM activity_events WHERE kind='report_ready'")
        ).one() == (UUID(accepted["id"]), b.now)


def ready_report(engine: Engine, root: Path) -> tuple[Browser, UUID]:
    from peakflow.reports.storage import Storage
    from peakflow.reports.worker import Worker

    b, _ = registered(engine)
    create(b)
    accepted = call(b, "reportCreate", request(b))
    identity = UUID(accepted["id"])
    Worker(engine, Storage(root), lambda: b.now).run(identity)
    return b, identity


def test_download_slots_head_range_cleanup_and_open_inode(engine: Engine, tmp_path: Path) -> None:
    from peakflow.reports.download import FileResponse, Unsatisfied, download
    from peakflow.reports.maintenance import cleanup
    from peakflow.reports.storage import Storage

    b, identity = ready_report(engine, tmp_path)
    storage = Storage(tmp_path)
    head = download(engine, storage, identity, b.cookies, b.now, None, True)
    assert isinstance(head, dict) and int(head["Content-Length"]) > 100
    one = download(engine, storage, identity, b.cookies, b.now, "bytes=0-9", False)
    two = download(engine, storage, identity, b.cookies, b.now, "bytes=-10", False)
    assert isinstance(one, FileResponse) and isinstance(two, FileResponse)
    assert one.status_code == 206
    assert one.headers["content-range"].startswith("bytes 0-9/")
    with pytest.raises(Rejected, match="transfer_limit"):
        download(engine, storage, identity, b.cookies, b.now, None, False)
    assert isinstance(download(engine, storage, identity, b.cookies, b.now, None, True), dict)
    with pytest.raises(Unsatisfied):
        download(engine, storage, identity, b.cookies, b.now, "bytes=0-1,4-5", False)
    cleanup(engine, storage, b.now + timedelta(hours=1))
    assert one.transfer.file.read(5) == b"%PDF-"
    assert not list(tmp_path.glob("*.pdf"))
    with pytest.raises(Rejected, match="report_expired"):
        download(engine, storage, identity, b.cookies, b.now + timedelta(hours=1), None, False)
    one.transfer.close()
    two.transfer.close()
    with engine.connect() as db:
        assert (
            db.scalar(text("SELECT count(*) FROM report_transfers WHERE stopped_at IS NULL")) == 0
        )
        assert (
            db.scalar(text("SELECT count(*) FROM activity_events WHERE kind='report_ready'")) == 1
        )
        assert db.scalar(text("SELECT parameters FROM report_jobs")) is None
        assert db.scalar(text("SELECT count(*) FROM report_snapshots")) == 0


@pytest.mark.parametrize(
    ("ready_at", "offset", "local_stamp", "utc_stamp"),
    [
        (
            datetime(2026, 10, 29, 12, tzinfo=UTC),
            -14400,
            "2026-10-29_08-00-00",
            "2026-10-29_12-00-00",
        ),
        (
            datetime(2026, 11, 2, 0, 30, 45, tzinfo=UTC),
            -18000,
            "2026-11-01_19-30-45",
            "2026-11-02_00-30-45",
        ),
    ],
)
def test_download_stamp_survives_cleanup_and_uses_utc_for_legacy(
    engine: Engine,
    tmp_path: Path,
    ready_at: datetime,
    offset: int,
    local_stamp: str,
    utc_stamp: str,
) -> None:
    from peakflow.reports.download import FileResponse, download
    from peakflow.reports.maintenance import cleanup

    b, _ = registered(engine)
    create(b)
    b.now = ready_at
    request_range = {**parameters()["range"], "timezone": "America/New_York"}
    identity = UUID(call(b, "reportCreate", request(b, range=request_range))["id"])
    storage = Storage(tmp_path)
    Worker(engine, storage, lambda: b.now).run(identity)

    b.now += timedelta(minutes=11)
    cleanup(engine, storage, b.now)
    with engine.connect() as db:
        assert db.scalar(text("SELECT parameters FROM report_jobs")) is None
        assert db.scalar(text("SELECT count(*) FROM report_snapshots")) == 0

    current = call(b, "reportCurrent")
    assert current["available"][0]["ready_utc_offset_seconds"] == offset
    expected = f'attachment; filename="peakflow-report_{local_stamp}.pdf"'
    head = download(engine, storage, identity, b.cookies, b.now, None, True)
    assert isinstance(head, dict) and head["Content-Disposition"] == expected
    etag = head["ETag"]
    assert len(etag) == 66 and etag.startswith('"') and etag.endswith('"')
    for byte_range in (None, "bytes=0-9"):
        body = download(engine, storage, identity, b.cookies, b.now, byte_range, False)
        assert isinstance(body, FileResponse)
        try:
            assert body.headers["Content-Disposition"] == expected
            assert body.headers["ETag"] == etag
        finally:
            body.transfer.close()

    with engine.begin() as db:
        db.execute(text("UPDATE report_jobs SET ready_utc_offset_seconds=NULL"))
    assert call(b, "report", target=str(identity))["ready_utc_offset_seconds"] is None
    legacy = download(engine, storage, identity, b.cookies, b.now, None, True)
    assert isinstance(legacy, dict)
    assert (
        legacy["Content-Disposition"] == f'attachment; filename="peakflow-report_{utc_stamp}.pdf"'
    )
    assert legacy["ETag"] == etag


def test_live_renderer_lock_prevents_recovery_and_cleanup(engine: Engine, tmp_path: Path) -> None:
    from peakflow.reports.maintenance import cleanup
    from peakflow.reports.storage import Storage
    from peakflow.reports.worker import Worker

    b, _ = registered(engine)
    create(b)
    identity = UUID(call(b, "reportCreate", request(b))["id"])
    storage = Storage(tmp_path)
    worker = Worker(engine, storage, lambda: b.now)
    with storage.lock():
        job = worker.claim(identity)
        assert job is not None
        worker.model(job)
        partial = storage.path(identity, job["file_key"], True)
        partial.write_bytes(b"synthetic-partial")
        b.now += timedelta(seconds=40)
        worker.run(identity)
        cleanup(engine, storage, b.now)
        assert partial.exists()
        assert call(b, "report", target=str(identity))["state"] == "preparing"
    # Supervisor пометил принудительную остановку по timeout. Сам heartbeat
    # выше не давал права повтора; теперь flock подтверждает физическое завершение.
    with engine.begin() as db:
        db.execute(text("UPDATE service_control SET renderer_state='stopping'"))
    cleanup(engine, storage, b.now)
    assert not partial.exists()
    assert call(b, "report", target=str(identity))["state"] == "queued"
    worker.run(identity)
    assert call(b, "report", target=str(identity))["state"] == "queued"
    b.now += timedelta(seconds=10)
    worker.run(identity)
    assert call(b, "report", target=str(identity))["state"] == "ready"
    with engine.connect() as db:
        assert db.scalar(text("SELECT attempt FROM report_jobs")) == 2
        assert db.scalar(text("SELECT count(*) FROM report_snapshots")) == 1


def test_saved_model_cannot_mutate_nested_parameters(engine: Engine) -> None:
    from pydantic import ValidationError

    from peakflow.contract.reports import ReportParameters
    from peakflow.reports.snapshot import build

    b, _ = registered(engine)
    create(b)
    model = build(
        engine,
        UUID(b.call("session")["profile"]["id"]),
        ReportParameters.model_validate(parameters()),
        b.now,
    )
    with pytest.raises(ValidationError):
        model.parameters.range.timezone = "Europe/Moscow"
    with pytest.raises(ValidationError):
        model.context.measurements_revision = 999


def test_outbox_publish_failure_keeps_intent_and_redelivery_is_id_only(engine: Engine) -> None:
    from peakflow.reports.maintenance import dispatch

    b, _ = registered(engine)
    create(b)
    identity = call(b, "reportCreate", request(b))["id"]
    delivered: list[str] = []
    with pytest.raises(ConnectionError):
        dispatch(engine, failed_publish, b.now)
    dispatch(engine, delivered.append, b.now)
    assert delivered == []
    dispatch(engine, delivered.append, b.now + timedelta(seconds=30))
    assert delivered == [identity]
    dispatch(engine, delivered.append, b.now + timedelta(seconds=60))
    assert delivered == [identity, identity]


def failed_publish(identity: str) -> None:
    raise ConnectionError("synthetic-broker-unavailable")


def test_actual_http_get_head_range_and_owner_access(engine: Engine, tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from peakflow.app import create_app
    from peakflow.reports.storage import Storage
    from peakflow.reports.worker import Worker

    b, _ = registered(engine, now=datetime.now(UTC))
    create(b)
    identity = UUID(call(b, "reportCreate", request(b))["id"])
    storage = Storage(tmp_path)
    Worker(engine, storage, lambda: b.now).run(identity)
    client = TestClient(
        create_app(engine=engine, report_storage=storage), base_url="http://127.0.0.1:8000"
    )
    path = f"/api/v1/reports/{identity}/file"
    assert client.get(path).status_code == 403
    for name, value in b.cookies.items():
        client.cookies.set("pf-local-" + name, value)
    head = client.head(path)
    assert head.status_code == 200 and head.content == b""
    response = client.get(path, headers={"Range": "bytes=0-4"})
    assert response.status_code == 206 and response.content == b"%PDF-"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["accept-ranges"] == "bytes"
    invalid = client.get(path, headers={"Range": "bytes=999999999-"})
    assert invalid.status_code == 416
    assert invalid.headers["content-range"].startswith("bytes */")
    assert client.get(path).content.startswith(b"%PDF-")
    ack_path = f"/api/v1/reports/{identity}/downloaded"
    assert call(b, "report", target=str(identity))["downloaded"] is False
    assert client.post(ack_path, headers={"Origin": "http://127.0.0.1:5173"}).status_code == 403
    ack = client.post(
        ack_path,
        headers={
            "Origin": "http://127.0.0.1:5173",
            "X-CSRF-Token": b.csrf,
        },
    )
    assert ack.status_code == 200 and ack.json()["downloaded"] is True
    with engine.connect() as db:
        assert (
            db.scalar(text("SELECT count(*) FROM report_transfers WHERE stopped_at IS NULL")) == 0
        )


def test_file_request_rechecks_time_after_lock_and_owner_deletion(
    engine: Engine, tmp_path: Path
) -> None:
    from peakflow.reports.download import FileResponse, download
    from peakflow.reports.storage import Storage

    b, identity = ready_report(engine, tmp_path)
    storage = Storage(tmp_path)
    with pytest.raises(Rejected, match="report_expired"):
        download(
            engine,
            storage,
            identity,
            b.cookies,
            b.now,
            None,
            False,
            clock=lambda: b.now + timedelta(hours=1),
        )
    response = download(engine, storage, identity, b.cookies, b.now, None, False)
    assert isinstance(response, FileResponse)
    owner = UUID(b.call("session")["profile"]["id"])
    with engine.begin() as db:
        db.execute(
            text("UPDATE accounts SET deleted_at=:now WHERE id=:id"), {"now": b.now, "id": owner}
        )
    assert not response.transfer.active()
    with pytest.raises(Rejected, match="authentication_required"):
        download(engine, storage, identity, b.cookies, b.now, None, True)
    response.transfer.close()


def test_generation_fences_saved_model_and_unknown_death_is_not_retried(
    engine: Engine, tmp_path: Path
) -> None:
    from sqlalchemy.orm import Session

    from peakflow.db.queries import Queries
    from peakflow.reports.maintenance import cleanup
    from peakflow.reports.storage import Storage
    from peakflow.reports.worker import Worker

    b, _ = registered(engine)
    create(b)
    identity = UUID(call(b, "reportCreate", request(b))["id"])
    storage = Storage(tmp_path)
    worker = Worker(engine, storage, lambda: b.now)
    with storage.lock():
        job = worker.claim(identity)
        assert job is not None
        worker.model(job)
        with engine.begin() as db:
            db.execute(text("UPDATE service_control SET render_generation=render_generation+1"))
        with Session(engine) as s, s.begin(), pytest.raises(Rejected, match="report_expired"):
            worker.guard(Queries(s), job)
        assert not list(tmp_path.glob("*.pdf"))
    # Для неизвестного SIGKILL/OOM физическая остановка подтверждена flock,
    # но безопасная причина повтора не доказана. Вторую попытку не начинать.
    cleanup(engine, storage, b.now)
    assert call(b, "report", target=str(identity))["state"] == "failed"
    worker.run(identity)
    with engine.connect() as db:
        assert db.scalar(text("SELECT attempt FROM report_jobs")) == 1


def test_maximum_saved_job_with_concurrent_http_traffic(engine: Engine, tmp_path: Path) -> None:
    import json
    import subprocess
    import sys
    import time

    from fastapi.testclient import TestClient

    from peakflow.app import create_app
    from peakflow.reports.storage import Storage

    b, _ = registered(engine, now=datetime.now(UTC))
    owner = UUID(b.call("session")["profile"]["id"])
    with engine.begin() as db:
        schema = db.scalar(text("SELECT current_schema()"))
        db.execute(
            text(
                "INSERT INTO measurements(id,account_id,measured_on,period,pef,comment,cough,"
                "breathlessness,wheezing,chest_tightness) "
                "SELECT gen_random_uuid(),:owner,DATE '2016-01-01'+(i/2), "
                "CASE WHEN i%2=0 THEN 'am' ELSE 'pm' END,200+(i%600), "
                "repeat(E'Я\\n',13)||CASE WHEN i<1342 THEN 'ЯZ' ELSE 'Z' END,true,true,true,true "
                "FROM generate_series(0,3653) i"
            ),
            {"owner": owner},
        )
    configuration = {
        **parameters(),
        "range": {"start": "2016-01-01", "end": "2020-12-31", "timezone": "UTC"},
        "detail": "days",
    }
    accepted = call(b, "reportCreate", request(b, **configuration))
    output = tmp_path / "resources.json"
    with output.open("wb") as stdout:
        process = subprocess.Popen(
            [
                "prlimit",
                "--as=805306368",
                "--cpu=125",
                "--",
                sys.executable,
                str(Path(__file__).parents[1] / "report_job_probe.py"),
                str(schema),
                str(tmp_path),
                accepted["id"],
            ],
            stdout=stdout,
            stderr=subprocess.DEVNULL,
        )
        latencies: list[float] = []
        try:
            client = TestClient(
                create_app(engine=engine, report_storage=Storage(tmp_path)),
                base_url="http://127.0.0.1:8000",
            )
            for name, value in b.cookies.items():
                client.cookies.set("pf-local-" + name, value)
            while process.poll() is None and len(latencies) < 30:
                started = time.monotonic()
                result = client.post(
                    "/api/v1/diary/overview",
                    json={
                        "start": "2016-01-01",
                        "end": "2020-12-31",
                        "timezone": "UTC",
                        "detail": "days",
                    },
                    headers={"Origin": "http://127.0.0.1:5173", "X-CSRF-Token": b.csrf},
                )
                assert result.status_code == 200
                assert result.json()["statistics"]["measurement_count"] == 3654
                latencies.append(time.monotonic() - started)
                time.sleep(0.1)
            process.wait(timeout=125)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
        assert process.returncode == 0
    metrics = json.loads(output.read_text())
    assert metrics["wall_seconds"] < 120
    assert latencies
    metrics["api_requests"] = len(latencies)
    metrics["api_max_seconds"] = max(latencies)
    resources = Path("/tmp/peakflow-stage6")
    resources.mkdir(parents=True, exist_ok=True)
    (resources / "job-resources.json").write_text(json.dumps(metrics))
    assert call(b, "report", target=accepted["id"])["state"] == "ready"
    with engine.connect() as db:
        snapshot = db.scalar(text("SELECT payload FROM report_snapshots"))
        assert (
            sum(len(v["measurement"]["comment"]) for v in snapshot["calculated"]["entries"])
            == 100000
        )


def test_changed_comments_over_budget_fail_with_actual_count_before_snapshot(
    engine: Engine, tmp_path: Path
) -> None:
    from peakflow.reports.storage import Storage
    from peakflow.reports.worker import Worker

    b, _ = registered(engine)
    create(b)
    configuration = {
        "range": {"start": "2026-01-01", "end": "2026-10-29", "timezone": "UTC"},
        "detail": "days",
    }
    accepted = call(b, "reportCreate", request(b, **configuration))
    owner = UUID(b.call("session")["profile"]["id"])
    with engine.begin() as db:
        db.execute(
            text(
                "INSERT INTO measurements(id,account_id,measured_on,period,pef,comment) "
                "SELECT gen_random_uuid(),:owner,DATE '2026-01-01'+(i/2), "
                "CASE WHEN i%2=0 THEN 'am' ELSE 'pm' END,480,repeat('Z',500) "
                "FROM generate_series(0,200) i"
            ),
            {"owner": owner},
        )
    worker = Worker(engine, Storage(tmp_path), lambda: b.now)
    worker.run(UUID(accepted["id"]))
    result = call(b, "report", target=accepted["id"])
    assert result["state"] == "failed" and result["error_code"] == "report_comments_limit"
    assert result["comment_codepoints"] == 100506
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM report_snapshots")) == 0
        assert (
            db.scalar(text("SELECT count(*) FROM activity_events WHERE kind='report_ready'")) == 0
        )
    with pytest.raises(Rejected, match="report_comments_limit") as error:
        call(b, "reportCreate", request(b, **configuration))
    assert error.value.comment_codepoints == 100506
    excluded = call(b, "reportCreate", request(b, **configuration, include_comments=False))
    worker.run(UUID(excluded["id"]))
    assert call(b, "report", target=excluded["id"])["state"] == "ready"
    with engine.connect() as db:
        payload = db.scalar(text("SELECT payload FROM report_snapshots"))
        assert not any(e["measurement"]["comment"] for e in payload["calculated"]["entries"])


class RenameFailureWorker(Worker):
    def __init__(self, engine: Engine, storage: Storage, browser: Browser) -> None:
        super().__init__(engine, storage, lambda: browser.now)
        self.guards = 0

    def guard(self, q: Queries, job: RowMapping) -> None:
        super().guard(q, job)
        self.guards += 1
        if self.guards == 3:
            raise ConnectionError("synthetic-rename-before-ready")


class UnknownReadyCommitWorker(Worker):
    def execute(self, job: RowMapping) -> None:
        super().execute(job)
        raise ConnectionError("synthetic-ready-commit-response-lost")


class SupersededAttemptWorker(Worker):
    """Смоделировать устаревший исход после смены поколения в PostgreSQL."""

    def execute(self, job: RowMapping) -> None:
        """Зафиксировать следующее поколение и вернуть временный отказ старого."""
        with self.engine.begin() as db:
            db.execute(text("UPDATE service_control SET render_generation=render_generation+1"))
            db.execute(
                text(
                    "UPDATE report_jobs SET state='rendering',generation=generation+1 WHERE id=:id"
                ),
                {"id": job["id"]},
            )
        raise ConnectionError("synthetic-stale-attempt")


def test_stale_attempt_cannot_finish_or_release_renderer(engine: Engine, tmp_path: Path) -> None:
    b, _ = registered(engine)
    create(b)
    identity = UUID(call(b, "reportCreate", request(b))["id"])
    SupersededAttemptWorker(engine, Storage(tmp_path), lambda: b.now).run(identity)
    with engine.connect() as db:
        control = db.execute(
            text("SELECT renderer_id,renderer_state,render_generation FROM service_control")
        ).one()
        job = db.execute(
            text("SELECT state,generation,next_attempt_at FROM report_jobs WHERE id=:id"),
            {"id": identity},
        ).one()
    assert control.renderer_id == identity
    assert control.renderer_state == "running"
    assert job.state == "rendering"
    assert job.generation == control.render_generation
    assert job.next_attempt_at is None


def test_rename_gap_is_not_downloadable_and_retry_uses_fixed_snapshot(
    engine: Engine, tmp_path: Path
) -> None:
    from peakflow.reports.download import download
    from peakflow.reports.maintenance import cleanup

    b, _ = registered(engine)
    measurement = create(b)
    identity = UUID(call(b, "reportCreate", request(b))["id"])
    storage = Storage(tmp_path)
    RenameFailureWorker(engine, storage, b).run(identity)
    assert list(tmp_path.glob("*.pdf"))
    assert call(b, "report", target=str(identity))["state"] == "queued"
    with pytest.raises(Rejected, match="report_not_ready"):
        download(engine, storage, identity, b.cookies, b.now, None, False)
    b.mutate(
        "measurementDelete",
        "measurement_delete",
        {"expected_revision": 1},
        measurement["resource_id"],
    )
    cleanup(engine, storage, b.now)
    assert not list(tmp_path.glob("*.pdf"))
    b.now += timedelta(seconds=10)
    Worker(engine, storage, lambda: b.now).run(identity)
    assert call(b, "report", target=str(identity))["state"] == "ready"
    with engine.connect() as db:
        payload = db.scalar(text("SELECT payload FROM report_snapshots"))
        assert payload["calculated"]["entries"][0]["measurement"]["pef"] == 480
        assert db.scalar(text("SELECT count(*) FROM measurements")) == 0
        assert db.scalar(text("SELECT attempt FROM report_jobs")) == 2


def test_unknown_ready_commit_does_not_start_another_render(engine: Engine, tmp_path: Path) -> None:
    b, _ = registered(engine)
    create(b)
    identity = UUID(call(b, "reportCreate", request(b))["id"])
    UnknownReadyCommitWorker(engine, Storage(tmp_path), lambda: b.now).run(identity)
    assert call(b, "report", target=str(identity))["state"] == "ready"
    with engine.connect() as db:
        assert db.scalar(text("SELECT attempt FROM report_jobs")) == 1


def unavailable_connection() -> NoReturn:
    raise OperationalError("synthetic-unavailable", {}, RuntimeError("synthetic-db"))


def test_cleanup_never_guesses_orphans_when_postgres_unavailable(
    engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from peakflow.reports.maintenance import cleanup

    storage = Storage(tmp_path)
    orphan = storage.path(UUID(int=1), UUID(int=2), True)
    orphan.write_bytes(b"synthetic-partial")
    monkeypatch.setattr(engine, "connect", unavailable_connection)
    with pytest.raises(OperationalError):
        cleanup(engine, storage, datetime.now(UTC))
    assert orphan.exists()


def test_queue_deadline_is_effective_without_cleanup(engine: Engine) -> None:
    b, _ = registered(engine)
    create(b)
    identity = call(b, "reportCreate", request(b))["id"]
    b.now += timedelta(minutes=10)
    result = call(b, "report", target=identity)
    assert result["state"] == "failed" and result["error_code"] == "report_timeout"
    replacement = call(b, "reportCreate", request(b, name="После истечения ожидания"))
    assert replacement["id"] != identity and replacement["state"] == "queued"


class DeleteOwnerLater(Thread):
    def __init__(self, engine: Engine, owner: UUID) -> None:
        super().__init__()
        self.engine, self.owner = engine, owner

    def run(self) -> None:
        time.sleep(0.2)
        with self.engine.begin() as db:
            db.execute(
                text("UPDATE accounts SET deleted_at=clock_timestamp() WHERE id=:id"),
                {"id": self.owner},
            )


def blocked_render(model: ReportModel, path: Path) -> None:
    time.sleep(5)


def test_deleted_owner_stops_physical_render_and_confirms_slot(
    engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from peakflow.reports import worker as module
    from peakflow.reports.maintenance import cleanup

    b, _ = registered(engine)
    create(b)
    identity = UUID(call(b, "reportCreate", request(b))["id"])
    owner = UUID(b.call("session")["profile"]["id"])
    monkeypatch.setattr(module, "render", blocked_render)
    deletion = DeleteOwnerLater(engine, owner)
    deletion.start()
    started = time.monotonic()
    Worker(engine, Storage(tmp_path), lambda: b.now).run(identity)
    deletion.join(timeout=2)
    assert time.monotonic() - started < 3
    with engine.connect() as db:
        assert db.scalar(text("SELECT state FROM report_jobs")) == "cancelled"
        assert db.scalar(text("SELECT renderer_state FROM service_control")) == "stopped"
    cleanup(engine, Storage(tmp_path), b.now)
    assert not list(tmp_path.glob("*.part"))


def test_daily_budget_and_exact_retry_after(engine: Engine) -> None:
    b, _ = registered(engine)
    create(b)
    for batch in range(2):
        for _ in range(3):
            accepted = call(b, "reportCreate", request(b))
            with engine.begin() as db:
                db.execute(text("DELETE FROM report_jobs WHERE id=:id"), {"id": accepted["id"]})
        if batch == 0:
            with pytest.raises(Rejected, match="report_rate_limited") as error:
                call(b, "reportCreate", request(b))
            assert error.value.retry == 3600
            b.now += timedelta(hours=1)
    with pytest.raises(Rejected, match="report_rate_limited") as error:
        call(b, "reportCreate", request(b))
    assert error.value.retry == 23 * 3600
    b.now += timedelta(hours=23)
    assert call(b, "reportCreate", request(b))["state"] == "queued"


def test_quota_exemption_is_operator_only_and_revocation_counts_all_jobs(engine: Engine) -> None:
    from peakflow.accounts.report_permission import set_report_quota_exempt

    b, _ = registered(engine)
    owner = UUID(b.call("session")["profile"]["id"])
    create(b)
    set_report_quota_exempt(engine, owner, True)
    for _ in range(7):
        accepted = call(b, "reportCreate", request(b))
        with engine.begin() as db:
            db.execute(text("DELETE FROM report_jobs WHERE id=:id"), {"id": accepted["id"]})
    set_report_quota_exempt(engine, owner, False)
    with pytest.raises(Rejected, match="report_rate_limited") as error:
        call(b, "reportCreate", request(b))
    assert error.value.retry == 86400
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM report_requests")) == 7


def test_public_payload_cannot_enable_quota_exemption(engine: Engine) -> None:
    from pydantic import ValidationError

    b, _ = registered(engine)
    create(b)
    for field in ("report_quota_exempt", "account_id", "role", "email"):
        with pytest.raises(ValidationError):
            call(b, "reportCreate", request(b, **{field: True}))
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM report_requests")) == 0


def test_exemption_keeps_active_limit_and_owner_scope(engine: Engine, tmp_path: Path) -> None:
    from peakflow.accounts.report_permission import set_report_quota_exempt
    from peakflow.reports.download import download

    owner, identity = ready_report(engine, tmp_path)
    other = Browser(owner.service)
    from test_auth import code

    other.call("session")
    flow = other.start(email="other@example.invalid")
    other.mutate(
        "verify",
        "flow_verify",
        {"recipient": "primary", "code": code(engine, flow["id"])},
        flow["id"],
    )

    with engine.connect() as db:
        owner_id = db.scalar(
            text("SELECT account_id FROM report_jobs WHERE id=:id"), {"id": identity}
        )
    set_report_quota_exempt(engine, owner_id, True)
    active = call(owner, "reportCreate", request(owner))
    with pytest.raises(Rejected, match="report_active"):
        call(owner, "reportCreate", request(owner, name="Another"))
    assert call(owner, "reportCreate", request(owner))["id"] == active["id"]
    set_report_quota_exempt(engine, UUID(other.call("account")["id"]), True)
    with pytest.raises(Rejected, match="resource_not_found"):
        call(other, "report", target=str(identity))
    with pytest.raises(Rejected):
        download(engine, Storage(tmp_path), identity, other.cookies, other.now, None, True)


def test_profile_mass_assignment_and_re_registration_do_not_grant_right(engine: Engine) -> None:
    from pydantic import ValidationError

    from peakflow.accounts.report_permission import set_report_quota_exempt

    b, _ = registered(engine)
    owner = UUID(b.call("session")["profile"]["id"])
    for fields in ({"report_quota_exempt": True}, {"role": "admin"}, {"account_id": str(owner)}):
        from peakflow.contract.auth_models import ProfileUpdate

        payload = {
            "name": "A",
            "expected_revision": 1,
            **fields,
            "operation": b.permit("profile_update"),
        }
        with pytest.raises(ValidationError):
            ProfileUpdate.model_validate(payload)
    with engine.connect() as db:
        assert (
            db.scalar(text("SELECT report_quota_exempt FROM accounts WHERE id=:id"), {"id": owner})
            is False
        )
    set_report_quota_exempt(engine, owner, True)
    with engine.begin() as db:
        db.execute(
            text("UPDATE accounts SET deleted_at=:now WHERE id=:id"), {"id": owner, "now": b.now}
        )
    from test_auth import code

    fresh = Browser(b.service)
    fresh.now += timedelta(seconds=61)
    fresh.call("session")
    flow = fresh.start()
    fresh.mutate(
        "verify",
        "flow_verify",
        {"recipient": "primary", "code": code(engine, flow["id"])},
        flow["id"],
    )
    new_id = UUID(fresh.call("session")["profile"]["id"])
    assert new_id != owner
    with engine.connect() as db:
        assert (
            db.scalar(text("SELECT report_quota_exempt FROM accounts WHERE id=:id"), {"id": new_id})
            is False
        )


def test_quota_cleanup_keeps_day_budget_after_job_expiration(
    engine: Engine, tmp_path: Path
) -> None:
    from peakflow.reports.maintenance import cleanup

    b, _ = registered(engine)
    create(b)
    for _ in range(3):
        accepted = call(b, "reportCreate", request(b))
        with engine.begin() as db:
            db.execute(text("DELETE FROM report_jobs WHERE id=:id"), {"id": accepted["id"]})
    b.now += timedelta(hours=3)
    cleanup(engine, Storage(tmp_path), b.now)
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM report_requests")) == 3
    b.now += timedelta(hours=21)
    cleanup(engine, Storage(tmp_path), b.now)
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM report_requests")) == 0


def test_http_rejects_permission_injection_and_foreign_session(engine: Engine) -> None:
    from fastapi.testclient import TestClient
    from test_auth import code

    from peakflow.accounts.report_permission import set_report_quota_exempt
    from peakflow.app import create_app
    from peakflow.auth.service import AuthService

    service = AuthService(engine, clock=lambda: datetime.now(UTC))
    b = Browser(service)
    b.call("session")
    flow = b.start()
    b.mutate(
        "verify",
        "flow_verify",
        {"recipient": "primary", "code": code(engine, flow["id"])},
        flow["id"],
    )
    owner = UUID(b.call("account")["id"])
    client = TestClient(create_app(engine=engine), base_url="http://127.0.0.1:8000")
    for name, value in b.cookies.items():
        client.cookies.set("pf-local-" + name, value)
    headers = {"Origin": "http://127.0.0.1:5173", "X-CSRF-Token": b.csrf}
    permit = b.permit("profile_update")
    for changes in (
        {"report_quota_exempt": True},
        {"account_id": str(owner)},
        {"email": "admin@example.invalid"},
        {"role": "admin"},
    ):
        response = client.patch(
            "/api/v1/account",
            headers=headers,
            json={
                "operation": permit,
                "expected_revision": 1,
                "name": "Admin",
                **changes,
            },
        )
        assert response.status_code == 422
    assert "report_quota_exempt" not in client.get("/api/v1/account").json()
    assert (
        client.post(
            f"/api/v1/accounts/{owner}/report-quota-exemption",
            headers=headers,
            json={"enabled": True},
        ).status_code
        == 404
    )
    with engine.connect() as db:
        assert (
            db.scalar(text("SELECT report_quota_exempt FROM accounts WHERE id=:id"), {"id": owner})
            is False
        )
    other = Browser(service)
    other.call("session")
    other_flow = other.start("other@example.invalid")
    other.mutate(
        "verify",
        "flow_verify",
        {"recipient": "primary", "code": code(engine, other_flow["id"])},
        other_flow["id"],
    )
    other_id = UUID(other.call("account")["id"])
    set_report_quota_exempt(engine, other_id, True)
    # Подстановка чужой session без её browser не переносит проверенные полномочия.
    client.cookies.set("pf-local-session", other.cookies["session"])
    assert client.get("/api/v1/account").status_code == 403


@pytest.mark.parametrize("prior", [2, 5])
def test_competing_requests_at_last_hour_or_day_quota_slot(engine: Engine, prior: int) -> None:
    b, _ = registered(engine)
    create(b)
    for index in range(prior):
        if index == 3:
            b.now += timedelta(hours=1)
        accepted = call(b, "reportCreate", request(b))
        with engine.begin() as db:
            db.execute(text("DELETE FROM report_jobs WHERE id=:id"), {"id": accepted["id"]})
    first, second = request(b), request(b)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(call, b, "reportCreate", first)
        c = pool.submit(call, b, "reportCreate", second)
        identity = a.result()["id"]
        assert c.result()["id"] == identity
    with engine.begin() as db:
        assert db.scalar(text("SELECT count(*) FROM report_requests")) == prior + 1
        db.execute(text("DELETE FROM report_jobs WHERE id=:id"), {"id": identity})
    with pytest.raises(Rejected, match="report_rate_limited") as error:
        call(b, "reportCreate", request(b))
    assert error.value.retry == (3600 if prior == 2 else 23 * 3600)


def test_operator_permission_waits_for_account_admission_lock(engine: Engine) -> None:
    from concurrent.futures import TimeoutError

    from peakflow.accounts.report_permission import set_report_quota_exempt

    b, _ = registered(engine)
    owner = UUID(b.call("account")["id"])
    with ThreadPoolExecutor(max_workers=1) as pool:
        with engine.begin() as db:
            db.execute(text("SELECT id FROM accounts WHERE id=:id FOR UPDATE"), {"id": owner})
            changed = pool.submit(set_report_quota_exempt, engine, owner, True)
            with pytest.raises(TimeoutError):
                changed.result(timeout=0.1)
            assert (
                db.scalar(
                    text("SELECT report_quota_exempt FROM accounts WHERE id=:id"), {"id": owner}
                )
                is False
            )
        changed.result(timeout=3)
    with engine.connect() as db:
        assert (
            db.scalar(text("SELECT report_quota_exempt FROM accounts WHERE id=:id"), {"id": owner})
            is True
        )


def test_download_acknowledgement_is_expiring_owner_scoped_and_idempotent(
    engine: Engine, tmp_path: Path
) -> None:
    b, identity = ready_report(engine, tmp_path)
    job = str(identity)
    before = call(b, "report", target=job)
    assert before["downloaded"] is False
    foreign = Browser(b.service)
    foreign.call("session")
    flow = foreign.start("other-report-owner@example.invalid")
    from test_auth import code

    foreign.mutate(
        "verify",
        "flow_verify",
        {
            "recipient": "primary",
            "code": code(engine, flow["id"]),
        },
        flow["id"],
    )
    with pytest.raises(Rejected, match="resource_not_found"):
        call(foreign, "reportDownloaded", target=job)
    after = call(b, "reportDownloaded", target=job)
    assert after["downloaded"] is True
    assert after["available_until"] == before["available_until"]
    assert call(b, "reportDownloaded", target=job) == after
    assert call(b, "reportCurrent")["available"][0]["downloaded"] is True
    b.now += timedelta(hours=1)
    with pytest.raises(Rejected, match="report_expired"):
        call(b, "reportDownloaded", target=job)
    from peakflow.reports.maintenance import cleanup

    cleanup(engine, Storage(tmp_path), b.now)
    with engine.connect() as db:
        assert (
            db.scalar(text("SELECT downloaded FROM report_jobs WHERE id=:id"), {"id": identity})
            is False
        )


def test_account_delete_cancels_queued_pdf_and_purges_only_old_owner(
    engine: Engine,
    tmp_path: Path,
) -> None:
    from test_auth import PASSWORD

    from peakflow.reports.maintenance import cleanup

    b, _ = registered(engine)
    owner = b.call("account")["id"]
    create(b)
    job = call(b, "reportCreate", request(b))
    b.mutate("accountDelete", "account_delete", {"current_password": PASSWORD})
    Worker(engine, Storage(tmp_path), lambda: b.now).run(UUID(job["id"]))
    with engine.connect() as db:
        assert db.scalar(text("SELECT state FROM report_jobs")) == "cancelled"
        assert (
            db.scalar(text("SELECT deleted_at FROM accounts WHERE id=:id"), {"id": owner})
            is not None
        )
    cleanup(engine, Storage(tmp_path), b.now)
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM accounts WHERE id=:id"), {"id": owner}) == 0
        assert db.scalar(text("SELECT count(*) FROM report_snapshots")) == 0
    assert not list(tmp_path.glob("*.pdf"))


def test_auth_cleanup_keeps_revoked_session_until_transfer_stops(engine: Engine) -> None:
    from uuid import uuid4

    from peakflow.auth.local import cleanup

    b, _ = registered(engine)
    create(b)
    job = call(b, "reportCreate", request(b))
    with engine.begin() as db:
        session = db.execute(text("SELECT id,account_id FROM sessions LIMIT 1")).one()
        db.execute(
            text(
                "INSERT INTO report_transfers(id,job_id,account_id,session_id,generation,"
                "started_at,deadline_at) "
                "VALUES (:id,:job,:owner,:session,1,:now,:until)"
            ),
            {
                "id": uuid4(),
                "job": job["id"],
                "owner": session.account_id,
                "session": session.id,
                "now": b.now,
                "until": b.now + timedelta(minutes=10),
            },
        )
        db.execute(text("UPDATE sessions SET revoked_at=:now"), {"now": b.now})
    cleanup(engine, b.now + timedelta(days=91))
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM report_transfers")) == 1
        assert db.scalar(text("SELECT count(*) FROM sessions")) == 1
    with engine.begin() as db:
        db.execute(text("UPDATE report_transfers SET stopped_at=:now"), {"now": b.now})
    cleanup(engine, b.now + timedelta(days=91))
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM sessions")) == 0
