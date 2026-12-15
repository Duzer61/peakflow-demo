"""Защищённая выдача inode и слоты передачи с физическим подтверждением остановки."""

import asyncio
import os
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import BinaryIO
from uuid import UUID, uuid4

import anyio
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from peakflow.auth.access import read_access
from peakflow.db.queries import SERVICE_CONTROL_ID, Queries
from peakflow.errors import Rejected
from peakflow.reports.limits import (
    TRANSFER_ACCOUNT_LIMIT,
    TRANSFER_LIMIT_RETRY_SECONDS,
    TRANSFER_SERVICE_LIMIT,
    TRANSFER_TTL,
)
from peakflow.reports.service import owned
from peakflow.reports.storage import PhysicalLock, Storage

# ASGI принимает секунды, PostgreSQL получает тот же срок при резервировании слота.
TOTAL_SECONDS = TRANSFER_TTL.total_seconds()
# Предел простоя действует на каждую отправку, включая ожидание клиента.
IDLE_SECONDS = 30.0
# Размер порции ограничивает буфер и частоту проверки владельца между чтениями.
TRANSFER_CHUNK_BYTES = 64 * 1024
# Отдельная проверка прекращает передачу, даже когда отправка заблокирована.
TRANSFER_OWNER_POLL_SECONDS = 0.5


class Unsatisfied(Rejected):
    """Отказ Range с размером для обязательного Content-Range, без данных отчёта."""

    def __init__(self, size: int) -> None:
        """Сохранить только безопасный размер файла для ответа 416."""
        super().__init__("range_not_satisfiable")
        self.size = size


def byte_range(value: str | None, size: int) -> tuple[int, int]:
    """Принять единственный bytes Range; множественный/невалидный вернуть 416."""
    if value is None:
        return 0, size - 1
    try:
        if not value.startswith("bytes=") or "," in value:
            raise ValueError
        first, last = value[6:].split("-")
        if first:
            if (
                not first.isascii()
                or not first.isdigit()
                or (last and (not last.isascii() or not last.isdigit()))
            ):
                raise ValueError
            start, end = int(first), min(int(last), size - 1) if last else size - 1
        else:
            if not last.isascii() or not last.isdigit() or int(last) <= 0:
                raise ValueError
            start, end = max(0, size - int(last)), size - 1
        if start < 0 or start >= size or end < start:
            raise ValueError
        return start, end
    except ValueError, OverflowError:
        raise Unsatisfied(size) from None


class Transfer:
    """Владеть fd и flock от admission до физического окончания ASGI-ответа."""

    def __init__(
        self, engine: Engine, file: BinaryIO, lock: PhysicalLock, identity: UUID, owner: UUID
    ) -> None:
        """Принять владение уже открытыми ресурсами без нового I/O."""
        self.engine, self.file, self.lock, self.id, self.owner = engine, file, lock, identity, owner
        self.closed = False

    def active(self) -> bool:
        """Проверить удаление аккаунта до следующей порции; сбой БД прерывает поток."""
        with Session(self.engine) as s, s.begin():
            return (
                Queries(s).one(
                    "SELECT id FROM accounts WHERE id=:id AND deleted_at IS NULL", id=self.owner
                )
                is not None
            )

    def close(self) -> None:
        """Сначала остановить I/O, затем освободить PG-слот; при сбое БД flock докажет stop."""
        if self.closed:
            return
        self.closed = True
        self.file.close()
        self.lock.__exit__(None, None, None)
        with Session(self.engine) as s, s.begin():
            Queries(s).execute(
                "UPDATE report_transfers SET stopped_at=clock_timestamp() WHERE id=:id", id=self.id
            )


class FileResponse(StreamingResponse):
    """Передавать ограниченными порциями; таймер send включает backpressure клиента."""

    def __init__(
        self, transfer: Transfer, start: int, end: int, headers: dict[str, str], partial: bool
    ) -> None:
        """Сохранить диапазон и владение передачей до окончания ASGI-вызова."""
        super().__init__(
            iter(()),
            status_code=206 if partial else 200,
            media_type="application/pdf",
            headers=headers,
        )
        self.transfer, self.start, self.end = transfer, start, end

    async def stream_response(self, send: Send) -> None:
        """Проверять владельца между порциями, общий предел 10 минут/простой 30 секунд."""
        with anyio.fail_after(TOTAL_SECONDS):
            with anyio.fail_after(IDLE_SECONDS):
                await send(
                    {
                        "type": "http.response.start",
                        "status": self.status_code,
                        "headers": self.raw_headers,
                    }
                )
            await run_in_threadpool(self.transfer.file.seek, self.start)
            remaining = self.end - self.start + 1
            while remaining:
                if not await run_in_threadpool(self.transfer.active):
                    raise ConnectionAbortedError
                chunk = await run_in_threadpool(
                    self.transfer.file.read, min(TRANSFER_CHUNK_BYTES, remaining)
                )
                if not chunk:
                    raise ConnectionAbortedError
                with anyio.fail_after(IDLE_SECONDS):
                    await send({"type": "http.response.body", "body": chunk, "more_body": True})
                remaining -= len(chunk)
            with anyio.fail_after(IDLE_SECONDS):
                await send({"type": "http.response.body", "body": b"", "more_body": False})

    async def watch_owner(self, response_task: asyncio.Task[object]) -> None:
        """Прервать даже заблокированный send при удалении владельца/сбое проверки."""
        while True:
            await anyio.sleep(TRANSFER_OWNER_POLL_SECONDS)
            try:
                active = await run_in_threadpool(self.transfer.active)
            except Exception:
                active = False
            if not active:
                response_task.cancel()
                return

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Starlette отслеживает disconnect; finally не зависит от полного чтения тела."""
        task = asyncio.current_task()
        assert task is not None
        watcher = asyncio.create_task(self.watch_owner(task))
        try:
            await super().__call__(scope, receive, send)
        finally:
            watcher.cancel()
            with suppress(asyncio.CancelledError):
                await watcher
            # CancelScope не должен отменить освобождение fd при disconnect.
            with anyio.CancelScope(shield=True):
                await run_in_threadpool(self.transfer.close)


def download(
    engine: Engine,
    storage: Storage,
    identity: UUID,
    cookies: dict[str, str],
    now: datetime,
    range_header: str | None,
    head: bool,
    clock: Callable[[], datetime] | None = None,
) -> FileResponse | dict[str, str]:
    """Свежий доступ/срок, open и слот сериализуются с cleanup через service lock."""
    file, lock = None, None
    try:
        with Session(engine) as session, session.begin():
            q = Queries(session)
            q.one(f"SELECT id FROM service_control WHERE id={SERVICE_CONTROL_ID} FOR UPDATE")
            now = clock() if clock else now
            access = read_access(q, cookies, "", now, False)
            row = owned(q, access.account_id, str(identity), now)
            if row["state"] == "expired" or (
                row["state"] == "ready" and now >= row["access_until"]
            ):
                raise Rejected("report_expired")
            if row["state"] != "ready":
                raise Rejected("report_not_ready")
            try:
                file = storage.open(identity, row["file_key"])
            except FileNotFoundError:
                raise Rejected("report_file_lost") from None
            size = os.fstat(file.fileno()).st_size
            if size != row["file_size"]:
                raise Rejected("report_file_lost")
            # Range применим к GET. HEAD возвращает метаданные полного файла без body slot.
            start, end = byte_range(None if head else range_header, size)
            # Старые ready не содержат смещения. Абсолютный момент остаётся тем же,
            # а локальное время для имени в этом случае берём в UTC.
            ready = row["ready_at"].astimezone(UTC) + timedelta(
                seconds=row["ready_utc_offset_seconds"] or 0
            )
            filename = f"peakflow-report_{ready:%Y-%m-%d_%H-%M-%S}.pdf"
            headers = {
                "Accept-Ranges": "bytes",
                "Content-Length": str(end - start + 1),
                "Content-Disposition": f'attachment; filename="{filename}"',
                "ETag": f'"{row["file_digest"].hex()}"',
                "X-Robots-Tag": "noindex, nofollow, noarchive",
            }
            if range_header and not head:
                headers["Content-Range"] = f"bytes {start}-{end}/{size}"
            if head:
                file.close()
                return headers
            rows = q.rows(
                "SELECT account_id,generation FROM report_transfers WHERE stopped_at IS NULL"
            )
            if len(rows) >= TRANSFER_SERVICE_LIMIT or (
                sum(r["account_id"] == access.account_id for r in rows) >= TRANSFER_ACCOUNT_LIMIT
            ):
                raise Rejected("transfer_limit", TRANSFER_LIMIT_RETRY_SECONDS)
            transfer_id = uuid4()
            slot = next(
                n
                for n in range(1, TRANSFER_SERVICE_LIMIT + 1)
                if n not in {r["generation"] for r in rows}
            )
            lock = storage.transfer_lock(slot)
            q.execute(
                "INSERT INTO report_transfers(id,job_id,account_id,session_id,"
                "generation,started_at,"
                "deadline_at,heartbeat_at) VALUES(:id,:job,:owner,:session,:slot,"
                ":now,:deadline,:now)",
                id=transfer_id,
                job=identity,
                owner=access.account_id,
                session=access.session_id,
                slot=slot,
                now=now,
                deadline=now + TRANSFER_TTL,
            )
            response = FileResponse(
                Transfer(engine, file, lock, transfer_id, access.account_id),
                start,
                end,
                headers,
                bool(range_header),
            )
        return response
    except BaseException:
        if file:
            file.close()
        if lock:
            lock.__exit__(None, None, None)
        raise
