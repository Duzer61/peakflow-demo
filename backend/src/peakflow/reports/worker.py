"""Исполнение одного PDF под физической блокировкой и поколением PostgreSQL."""

import hashlib
import os
import signal
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from threading import Event, Thread
from types import FrameType
from typing import Literal, NoReturn
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from billiard.exceptions import SoftTimeLimitExceeded  # type: ignore[import-untyped]
from pydantic import ValidationError
from sqlalchemy import Engine, RowMapping
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from peakflow.activity.service import Event as ActivityEvent
from peakflow.activity.service import record
from peakflow.contract.reports import ReportParameters
from peakflow.db.queries import SERVICE_CONTROL_ID, Queries
from peakflow.errors import Rejected
from peakflow.reports.events import emit
from peakflow.reports.limits import (
    RENDERING_REPORT_STATES,
    REPORT_CARD_TTL,
    REPORT_FILE_TTL,
    REPORT_HEARTBEAT_SECONDS,
    REPORT_MAX_ATTEMPTS,
    REPORT_OWNER_POLL_SECONDS,
    REPORT_SOFT_LIMIT_SECONDS,
)
from peakflow.reports.model import SUPPORTED_REPORT_FORMATS, CommentsLimitExceeded, ReportModel
from peakflow.reports.renderer import render
from peakflow.reports.repository import (
    cancel,
    finish,
    locked_control,
    mark_renderer_stopped,
    owns_renderer,
    recover_renderer,
    retry_or_finish,
)
from peakflow.reports.snapshot import build
from peakflow.reports.storage import Storage

# Проверяем сигнатуру и наличие маркера завершения в ограниченном хвосте файла.
PDF_SIGNATURE = b"%PDF-"
PDF_TRAILER_SCAN_BYTES = 1024
# Читаем PDF для контрольной суммы порциями, независимо от размера выдачи.
PDF_DIGEST_CHUNK_BYTES = 64 * 1024
# Нулевое значение setitimer выключает сигнал даже при уже истёкшем сроке.
ATTEMPT_TIMER_MIN_SECONDS = 0.001
# Ожидание heartbeat ограничено, чтобы его сбой не удерживал рендер бесконечно.
HEARTBEAT_JOIN_TIMEOUT_SECONDS = 6


@dataclass(frozen=True)
class _AttemptFailure:
    """Служебный исход без данных отчёта или текста исключения."""

    code: Literal[
        "report_timeout",
        "report_comments_limit",
        "report_empty",
        "report_render_failed",
        "report_format_unsupported",
    ]
    retryable: bool = False


def attempt_timeout(signum: int, frame: FrameType | None) -> NoReturn:
    """Прервать подготовку/вёрстку по ближайшему soft/job deadline в prefork-child."""
    raise SoftTimeLimitExceeded


def cancel_attempt(signum: int, frame: FrameType | None) -> NoReturn:
    """Отменить физическую подготовку после удаления владельца/отзыва поколения."""
    raise Rejected("report_cancelled")


class UnsupportedFormat(ValueError):
    """Сохранённый формат не может быть прочитан без пересчёта/потери данных."""


class Heartbeat(Thread):
    """Сообщать живость попытки; потеря связи не означает подтверждённую смерть."""

    def __init__(
        self, engine: Engine, job: UUID, generation: int, clock: Callable[[], datetime]
    ) -> None:
        """Создать daemon без запуска; Event останавливает ожидание немедленно."""
        super().__init__(daemon=True)
        self.engine, self.job, self.generation, self.clock = engine, job, generation, clock
        self.done = Event()

    def run(self) -> None:
        """Следить за отзывом/поколением; heartbeat раз в10 секунд, stop до1 секунды."""
        ticks = 0
        while not self.done.wait(REPORT_OWNER_POLL_SECONDS):
            ticks += REPORT_OWNER_POLL_SECONDS
            try:
                with Session(self.engine) as s, s.begin():
                    q = Queries(s)
                    current = q.one(
                        "SELECT c.render_generation,c.renderer_id,a.deleted_at "
                        "FROM service_control c JOIN report_jobs j ON j.id=:id "
                        f"JOIN accounts a ON a.id=j.account_id WHERE c.id={SERVICE_CONTROL_ID}",
                        id=self.job,
                    )
                    if self.done.is_set():
                        return
                    if (
                        not current
                        or current["deleted_at"]
                        or current["render_generation"] != self.generation
                        or current["renderer_id"] != self.job
                    ):
                        os.kill(os.getpid(), signal.SIGUSR2)
                        return
                    if ticks % REPORT_HEARTBEAT_SECONDS == 0:
                        q.execute(
                            "UPDATE service_control SET heartbeat_at=:now, "
                            "renderer_state=CASE WHEN renderer_state='suspect' THEN 'running' "
                            f"ELSE renderer_state END WHERE id={SERVICE_CONTROL_ID} "
                            "AND renderer_id=:id AND render_generation=:generation",
                            now=self.clock(),
                            id=self.job,
                            generation=self.generation,
                        )
            except DBAPIError:
                # БД недоступна: подтверждения stop нет, физический flock остаётся.
                pass


class Worker:
    """Один task prefork-child; PG фиксирует бюджет, flock подтверждает физический stop."""

    def __init__(self, engine: Engine, storage: Storage, clock: Callable[[], datetime]) -> None:
        """Сохранить зависимости без SQL; engine создаётся после fork в точке запуска."""
        self.engine, self.storage, self.clock = engine, storage, clock

    def claim(self, identity: UUID) -> RowMapping | None:
        """
        Зарезервировать поколение под service→account→job locks.

        Вызывающий уже держит flock, поэтому покинутую попытку можно сверить
        до резервирования. Новая попытка доступна только после commit.
        """
        now = self.clock()
        with Session(self.engine) as session, session.begin():
            q = Queries(session)
            control = locked_control(q)
            assert control is not None
            recover_renderer(q, control, now)
            owner = q.one("SELECT account_id FROM report_jobs WHERE id=:id", id=identity)
            if owner is None:
                return None
            account = q.one(
                "SELECT deleted_at FROM accounts WHERE id=:id FOR UPDATE", id=owner["account_id"]
            )
            row = q.one("SELECT * FROM report_jobs WHERE id=:id FOR UPDATE", id=identity)
            assert row is not None
            if row["state"] != "queued":
                return None
            if not account or account["deleted_at"]:
                cancel(q, identity, now)
                return None
            if now >= row["deadline_at"] or (
                row["attempt"] == 0 and now >= row["first_start_until"]
            ):
                finish(q, identity, now, "report_timeout")
                return None
            if row["next_attempt_at"] and now < row["next_attempt_at"]:
                return None
            if row["attempt"] >= REPORT_MAX_ATTEMPTS:
                finish(q, identity, now, "report_timeout")
                return None
            generation = control["render_generation"] + 1
            q.execute(
                "UPDATE service_control SET renderer_id=:id,renderer_state='running',"
                "render_generation=:generation,heartbeat_at=:now,stopped_at=NULL "
                f"WHERE id={SERVICE_CONTROL_ID}",
                id=identity,
                generation=generation,
                now=now,
            )
            q.execute(
                "UPDATE report_jobs SET state='preparing',attempt=attempt+1,"
                "generation=:generation,file_key=:key,heartbeat_at=:now WHERE id=:id",
                id=identity,
                generation=generation,
                key=uuid4(),
                now=now,
            )
            return q.one("SELECT * FROM report_jobs WHERE id=:id", id=identity)

    def model(self, job: RowMapping) -> ReportModel:
        """Использовать прежний snapshot без пересчёта; новый сохранить ДО вёрстки."""
        with Session(self.engine) as session, session.begin():
            saved = Queries(session).one(
                "SELECT * FROM report_snapshots WHERE job_id=:id", id=job["id"]
            )
        if saved:
            if saved["format_version"] not in SUPPORTED_REPORT_FORMATS:
                raise UnsupportedFormat("report_format_unsupported")
            try:
                restored = ReportModel.model_validate(saved["payload"])
            except ValidationError:
                raise UnsupportedFormat("report_format_unsupported") from None
            if restored.format_version != saved["format_version"]:
                raise UnsupportedFormat("report_format_unsupported")
            return restored
        model = build(
            self.engine,
            job["account_id"],
            ReportParameters.model_validate(job["parameters"]),
            self.clock(),
        )
        with Session(self.engine) as session, session.begin():
            q = Queries(session)
            self.guard(q, job)
            q.execute(
                "INSERT INTO report_snapshots(job_id,account_id,format_version,calculation_version,"
                "prepared_at,payload) VALUES(:id,:owner,:format,:version,:now,"
                "CAST(:payload AS jsonb))",
                id=job["id"],
                owner=job["account_id"],
                format=model.format_version,
                version=model.context.calculation_version,
                now=model.prepared_at,
                payload=model.model_dump_json(),
            )
        return model

    def guard(self, q: Queries, job: RowMapping) -> None:
        """Не допустить запись/ready старым поколением, после удаления или deadline."""
        control = locked_control(q)
        a = q.one("SELECT deleted_at FROM accounts WHERE id=:id FOR UPDATE", id=job["account_id"])
        current = q.one("SELECT * FROM report_jobs WHERE id=:id FOR UPDATE", id=job["id"])
        if (
            not a
            or a["deleted_at"]
            or not current
            or not owns_renderer(control, job["id"], job["generation"])
            or current["generation"] != job["generation"]
            or current["state"] not in RENDERING_REPORT_STATES
            or self.clock() >= current["deadline_at"]
        ):
            raise Rejected("report_expired")

    def execute(self, job: RowMapping) -> None:
        """Отрендерить собственный файл; fsync/проверка/rename предшествуют guarded ready."""
        model = self.model(job)
        with Session(self.engine) as session, session.begin():
            q = Queries(session)
            self.guard(q, job)
            q.execute("UPDATE report_jobs SET state='rendering' WHERE id=:id", id=job["id"])
        partial = self.storage.path(job["id"], job["file_key"], True)
        # O_EXCL исключает случайную перезапись даже при ошибочной повторной доставке.
        fd = os.open(partial, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        os.close(fd)
        render(model, partial)
        digest = hashlib.sha256()
        with partial.open("rb+") as stream:
            if stream.read(len(PDF_SIGNATURE)) != PDF_SIGNATURE:
                raise ValueError("report_render_failed")
            stream.seek(-min(PDF_TRAILER_SCAN_BYTES, partial.stat().st_size), os.SEEK_END)
            if b"%%EOF" not in stream.read():
                raise ValueError("report_render_failed")
            stream.seek(0)
            while chunk := stream.read(PDF_DIGEST_CHUNK_BYTES):
                digest.update(chunk)
            os.fsync(stream.fileno())
        size = partial.stat().st_size
        final = self.storage.path(job["id"], job["file_key"])
        os.replace(partial, final)
        directory = os.open(self.storage.root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        with Session(self.engine) as session, session.begin():
            q = Queries(session)
            self.guard(q, job)
            now = self.clock()
            # Фиксируем смещение на момент ready под тем же fencing. После очистки
            # параметров имя и подпись не зависят от зоны браузера или версии tzdata.
            offset = now.astimezone(ZoneInfo(model.parameters.range.timezone)).utcoffset()
            assert offset is not None
            q.execute(
                "UPDATE report_jobs SET state='ready',ready_at=:now,access_until=:until,"
                "ready_utc_offset_seconds=:offset,"
                "terminal_at=:now,cleanup_at=:cleanup,file_size=:size,file_digest=:digest "
                "WHERE id=:id",
                id=job["id"],
                now=now,
                until=now + REPORT_FILE_TTL,
                offset=int(offset.total_seconds()),
                cleanup=now + REPORT_CARD_TTL,
                size=size,
                digest=digest.digest(),
            )
            q.execute(
                "UPDATE report_snapshots SET cleanup_at=:now WHERE job_id=:id",
                id=job["id"],
                now=now,
            )
        record(self.engine, ActivityEvent(job["account_id"], "report_ready", job["id"], now))

    def run(self, identity: UUID) -> None:
        """Владеть flock от захвата до финализации. Повторы решает PostgreSQL."""
        try:
            lock = self.storage.lock()
        except BlockingIOError:
            return
        with lock:
            job = self.claim(identity)
            if job is None:
                return
            request_id = uuid4()
            emit("report_attempt_started", request_id)
            failure = self._run_attempt(job)
            self._finalize_attempt(job, failure)
            emit("report_attempt_finished", request_id)

    def _run_attempt(self, job: RowMapping) -> _AttemptFailure | None:
        """
        Выполнить одну попытку под таймером и heartbeat.

        После возврата таймер снят и heartbeat получил команду завершения.
        При превышении лимита комментариев сохраняется их размер без текста.
        Переход при отказе выполняет финализация.
        """
        heartbeat = Heartbeat(self.engine, job["id"], job["generation"], self.clock)
        previous_cancel = signal.signal(signal.SIGUSR2, cancel_attempt)
        heartbeat.start()
        previous_handler = signal.signal(signal.SIGALRM, attempt_timeout)
        try:
            # Независимый hard-limit Celery сохраняется. Локальный таймер
            # не позволяет позднему повтору пережить исходный срок задания.
            remaining = max(
                ATTEMPT_TIMER_MIN_SECONDS, (job["deadline_at"] - self.clock()).total_seconds()
            )
            signal.setitimer(signal.ITIMER_REAL, min(REPORT_SOFT_LIMIT_SECONDS, remaining))
            self.execute(job)
        except SoftTimeLimitExceeded, DBAPIError, ConnectionError:
            return _AttemptFailure("report_timeout", retryable=True)
        except CommentsLimitExceeded as error:
            with Session(self.engine) as s, s.begin():
                Queries(s).execute(
                    "UPDATE report_jobs SET comment_codepoints=:total WHERE id=:id "
                    "AND generation=:generation",
                    id=job["id"],
                    total=error.total,
                    generation=job["generation"],
                )
            return _AttemptFailure("report_comments_limit")
        except Rejected as error:
            return _AttemptFailure(
                "report_empty" if error.code == "report_empty" else "report_render_failed"
            )
        except UnsupportedFormat:
            return _AttemptFailure("report_format_unsupported")
        except Exception:
            return _AttemptFailure("report_render_failed")
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            heartbeat.done.set()
            heartbeat.join(timeout=HEARTBEAT_JOIN_TIMEOUT_SECONDS)
            # Не возвращать SIGUSR2 к default, пока поток ещё может сообщить
            # об отмене. При позднем SQL done запрещает ему новые сигналы.
            signal.signal(signal.SIGALRM, previous_handler)
            if not heartbeat.is_alive():
                signal.signal(signal.SIGUSR2, previous_cancel)
        return None

    def _finalize_attempt(self, job: RowMapping, failure: _AttemptFailure | None) -> None:
        """
        Под flock и service→account→job locks записать исход своего поколения.

        Если commit ready уже состоялся, поздняя ошибка не возвращает job в
        очередь. При удалении владельца приоритет у отмены. SQL-слот закрывается
        после окончания физической работы, пока flock ещё удерживается.
        """
        identity: UUID = job["id"]
        with Session(self.engine) as session, session.begin():
            q = Queries(session)
            control = locked_control(q)
            if not owns_renderer(control, identity, job["generation"]):
                return
            owner = q.one(
                "SELECT deleted_at FROM accounts WHERE id=:id FOR UPDATE", id=job["account_id"]
            )
            current = q.one("SELECT state FROM report_jobs WHERE id=:id FOR UPDATE", id=identity)
            if not owner or owner["deleted_at"]:
                cancel(q, identity, self.clock())
            elif failure and current and current["state"] in RENDERING_REPORT_STATES:
                retry_or_finish(q, job, self.clock(), failure.code, retryable=failure.retryable)
            mark_renderer_stopped(q, self.clock())
