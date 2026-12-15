"""Celery PDF-only: брокер получает UUID, result backend отсутствует."""

import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from celery import Celery  # type: ignore[import-untyped]
from sqlalchemy import create_engine

from peakflow.config import POSTGRES_BOUNDED_OPTIONS, load_settings
from peakflow.release.events import configure_stage_events
from peakflow.release.health import maintenance_completed
from peakflow.reports.limits import (
    REPORT_BROKER_VISIBILITY_SECONDS,
    REPORT_HARD_LIMIT_SECONDS,
    REPORT_SOFT_LIMIT_SECONDS,
)
from peakflow.reports.maintenance import cleanup, dispatch
from peakflow.reports.storage import Storage
from peakflow.reports.supervision import PDFTask
from peakflow.reports.worker import Worker


def utc_now() -> datetime:
    """Прочитать серверные UTC-часы без продления пользовательских сроков."""
    return datetime.now(UTC)


def storage_path() -> Path:
    """Разделить private volume локальных профилей; production по-прежнему запрещён."""
    return load_settings().report_directory


# Имена согласуют публикацию UUID и регистрацию его обработчика.
TASK_NAME = "peakflow.report"
TASK_QUEUE = "pdf"
# Интервал проверки outbox и фоновой очистки для этой роли.
MAINTENANCE_POLL_SECONDS = 5


if load_settings().deployed:
    configure_stage_events("pdf-maintenance" if __name__ == "__main__" else "pdf-worker")


app = Celery("peakflow-pdf", broker=load_settings().redis_url, backend=None)
app.conf.update(
    task_ignore_result=True,
    task_serializer="json",
    accept_content=["json"],
    task_default_queue=TASK_QUEUE,
    worker_concurrency=1,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_soft_time_limit=REPORT_SOFT_LIMIT_SECONDS,
    task_time_limit=REPORT_HARD_LIMIT_SECONDS,
    broker_transport_options={"visibility_timeout": REPORT_BROKER_VISIBILITY_SECONDS},
    worker_hijack_root_logger=False,
    worker_redirect_stdouts=False,
    task_send_sent_event=False,
    worker_send_task_events=False,
)


def report(identity: str) -> None:
    """Engine создаётся после fork; сообщения неизвестного/удалённого ID без эффекта."""
    try:
        job = UUID(identity)
    except ValueError:
        return
    engine = create_engine(
        load_settings().database_url,
        hide_parameters=True,
        connect_args={"options": POSTGRES_BOUNDED_OPTIONS},
    )
    try:
        Worker(engine, Storage(storage_path()), utc_now).run(job)
    finally:
        engine.dispose()


app.task(name=TASK_NAME, typing=True, base=PDFTask)(report)


def publish(identity: str) -> None:
    """Передать только ID; не логировать параметры/текст исключения брокера."""
    app.send_task(TASK_NAME, args=[identity], queue=TASK_QUEUE, ignore_result=True)


def main() -> None:
    """Отдельный maintenance-цикл восстанавливает доставку и очищает private volume."""
    engine = create_engine(
        load_settings().database_url,
        hide_parameters=True,
        connect_args={"options": POSTGRES_BOUNDED_OPTIONS},
    )
    storage = Storage(storage_path())
    try:
        while True:
            try:
                now = utc_now()
                cleanup(engine, storage, now)
                dispatch(engine, publish, now)
                if load_settings().deployed:
                    maintenance_completed()
            except Exception:
                # Не выводить SQL/broker exceptions: они могут содержать payload.
                pass
            time.sleep(MAINTENANCE_POLL_SECONDS)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
