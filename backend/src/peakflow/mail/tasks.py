"""Отдельная локальная mail-очередь: брокер получает только UUID поручения."""

import time
from contextlib import nullcontext
from datetime import UTC, datetime
from uuid import UUID

from celery import Celery  # type: ignore[import-untyped]
from sqlalchemy import create_engine

from peakflow.activity.maintenance import cleanup as cleanup_activity
from peakflow.auth.local import cleanup as cleanup_auth
from peakflow.config import load_settings
from peakflow.mail.events import emit
from peakflow.mail.limits import ATTEMPT_SECONDS
from peakflow.mail.maintenance import cleanup, dispatch
from peakflow.mail.transport import send
from peakflow.mail.worker import Worker
from peakflow.release.events import configure_stage_events
from peakflow.release.gate import MAIL_GATE, admit
from peakflow.release.health import maintenance_completed
from peakflow.security.encryption import mail_payload_key

# Имена согласуют публикацию UUID и регистрацию его обработчика.
TASK_NAME = "peakflow.mail"
TASK_QUEUE = "mail"
# В Redis-транспорте 0 обслуживается первым, 9 последним. Prefetch=1
# оставляет впереди обычной почты максимум одну уже начатую bulk-попытку.
MAIL_PRIORITY = 0
BROADCAST_PRIORITY = 9
# Интервал проверки outbox и фоновой очистки для этой роли.
MAINTENANCE_POLL_SECONDS = 5


if load_settings().deployed:
    configure_stage_events("mail-maintenance" if __name__ == "__main__" else "mail-worker")


app = Celery("peakflow-mail", broker=load_settings().redis_url, backend=None)
app.conf.update(
    task_ignore_result=True,
    task_serializer="json",
    accept_content=["json"],
    task_default_queue=TASK_QUEUE,
    worker_concurrency=1,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_time_limit=ATTEMPT_SECONDS,
    worker_hijack_root_logger=False,
    worker_redirect_stdouts=False,
    task_send_sent_event=False,
    worker_send_task_events=False,
)


def utc_now() -> datetime:
    """Прочитать UTC для проверки исходных дедлайнов."""
    return datetime.now(UTC)


def mail(identity: str) -> None:
    """Создать engine после fork, неизвестный ID не имеет эффекта."""
    try:
        job = UUID(identity)
    except ValueError:
        return
    settings = load_settings()
    directory = settings.gate_directory
    with admit(directory, MAIL_GATE) if directory is not None else nullcontext(True) as accepted:
        if accepted:
            run_mail(job)


def run_mail(job: UUID) -> None:
    """Выполнить claim и SMTP, пока обработчик удерживает барьер стенда."""
    # Отказ загрузки ключа не превращает ожидающие поручения в failed.
    try:
        mail_payload_key()
        engine = create_engine(load_settings().database_url, hide_parameters=True)
    except ValueError:
        emit("mail_worker_unavailable")
        return
    try:
        Worker(engine, send, utc_now).run(job)
    except Exception:
        # Sending после неизвестного commit завершит maintenance как unknown.
        # Не отдавать Celery исходное исключение SQL/криптографии.
        emit("mail_worker_unavailable")
    finally:
        engine.dispose()


app.task(name=TASK_NAME, typing=True)(mail)


def publish(identity: str, *, priority: int = MAIL_PRIORITY) -> None:
    """Публиковать только UUID в отдельную очередь."""
    app.send_task(
        TASK_NAME, args=[identity], queue=TASK_QUEUE, ignore_result=True, priority=priority
    )


def publish_broadcast(identity: str) -> None:
    """Дать письму рассылки меньший приоритет в той же Redis-очереди."""
    publish(identity, priority=BROADCAST_PRIORITY)


def main() -> None:
    """Обслуживать доставку и сроки независимо от тяжёлой PDF-очереди."""
    engine = create_engine(load_settings().database_url, hide_parameters=True)
    try:
        while True:
            try:
                now = utc_now()
                cleanup(engine, now)
                dispatch(engine, publish, now, publish_bulk=publish_broadcast)
                if load_settings().deployed:
                    cleanup_auth(engine, now)
                    maintenance_completed()
                cleanup_activity(engine, now)
            except Exception:
                # Исключение драйвера/брокера не является безопасным журналом.
                emit("mail_maintenance_unavailable")
            time.sleep(MAINTENANCE_POLL_SECONDS)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
