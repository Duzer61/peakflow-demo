"""ASGI backpressure/disconnect освобождают физический fd и долговечный PG-слот."""

import asyncio
from datetime import timedelta
from pathlib import Path

import anyio
import pytest
from sqlalchemy import Engine, text
from starlette.requests import ClientDisconnect
from starlette.types import Message
from test_diary import engine as engine
from test_reports import ready_report

from peakflow.reports import download as d
from peakflow.reports.maintenance import cleanup
from peakflow.reports.storage import Storage

pytestmark = [pytest.mark.integration, pytest.mark.allow_hosts(["127.0.0.1"])]


def test_cleanup_preserves_transfer_until_physical_stop(engine: Engine, tmp_path: Path) -> None:
    """Сверка сохраняет истёкшую карточку, пока открыт fd передачи."""
    b, identity = ready_report(engine, tmp_path)
    storage = Storage(tmp_path)
    response = d.download(engine, storage, identity, b.cookies, b.now, None, False)
    assert isinstance(response, d.FileResponse)
    cleanup_at = b.now + timedelta(days=1)

    # Имитация остановки процесса без записи stopped_at в PostgreSQL.
    with response.transfer.lock, response.transfer.file:
        cleanup(engine, storage, cleanup_at)
        with engine.connect() as db:
            transfer = db.execute(text("SELECT id,stopped_at FROM report_transfers")).one_or_none()
            assert transfer == (response.transfer.id, None)
            assert db.scalar(text("SELECT state FROM report_jobs")) == "expired"

    cleanup(engine, storage, cleanup_at)
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM report_transfers")) == 0
        assert db.scalar(text("SELECT count(*) FROM report_jobs")) == 0


class StalledSend:
    async def __call__(self, message: Message) -> None:
        if message["type"] == "http.response.body":
            await anyio.sleep(2)


class DisconnectedSend:
    async def __call__(self, message: Message) -> None:
        raise OSError("synthetic-disconnect")


async def disconnected_receive() -> Message:
    return {"type": "http.disconnect"}


async def deliver(response: d.FileResponse, sender: StalledSend | DisconnectedSend) -> None:
    await response({"type": "http", "asgi": {"spec_version": "2.4"}}, disconnected_receive, sender)


@pytest.mark.parametrize("kind", ["idle", "total", "disconnect"])
def test_response_failure_releases_fd_and_slot(
    engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    b, identity = ready_report(engine, tmp_path)
    response = d.download(engine, Storage(tmp_path), identity, b.cookies, b.now, None, False)
    assert isinstance(response, d.FileResponse)
    if kind == "idle":
        monkeypatch.setattr(d, "IDLE_SECONDS", 0.02)
    if kind == "total":
        monkeypatch.setattr(d, "TOTAL_SECONDS", 0.02)
    with pytest.raises(ClientDisconnect) as failure:
        asyncio.run(
            deliver(response, DisconnectedSend() if kind == "disconnect" else StalledSend())
        )
    if kind != "disconnect":
        assert isinstance(failure.value.__context__, TimeoutError)
    assert response.transfer.file.closed
    with engine.connect() as db:
        assert (
            db.scalar(text("SELECT count(*) FROM report_transfers WHERE stopped_at IS NULL")) == 0
        )
        assert db.scalar(text("SELECT state FROM report_jobs")) == "ready"


class DeleteDuringSend:
    def __init__(self, engine: Engine, owner: object) -> None:
        self.engine, self.owner = engine, owner
        self.sent = 0

    async def __call__(self, message: Message) -> None:
        if message["type"] == "http.response.body":
            with self.engine.begin() as db:
                db.execute(
                    text("UPDATE accounts SET deleted_at=clock_timestamp() WHERE id=:id"),
                    {"id": self.owner},
                )
            await anyio.sleep(2)
            self.sent += 1


async def deletion_delivery(response: d.FileResponse, sender: DeleteDuringSend) -> None:
    await response({"type": "http", "asgi": {"spec_version": "2.4"}}, disconnected_receive, sender)


def test_deletion_interrupts_even_blocked_send(engine: Engine, tmp_path: Path) -> None:
    b, identity = ready_report(engine, tmp_path)
    response = d.download(engine, Storage(tmp_path), identity, b.cookies, b.now, None, False)
    assert isinstance(response, d.FileResponse)
    sender = DeleteDuringSend(engine, response.transfer.owner)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(deletion_delivery(response, sender))
    assert sender.sent == 0
    assert response.transfer.file.closed
    with engine.connect() as db:
        assert (
            db.scalar(text("SELECT count(*) FROM report_transfers WHERE stopped_at IS NULL")) == 0
        )
