"""Синтетическая проверка prefork без продуктовых задач и result backend."""

# Celery не поставляет py.typed; исключение ограничено сторонним импортом теста.
from celery import Celery  # type: ignore[import-untyped]
from redis import Redis

from peakflow.config import Settings

app = Celery("probe", broker=Settings("test").redis_url, backend=None)
app.conf.update(task_ignore_result=True, task_serializer="json", accept_content=["json"])


def probe(key: str) -> None:
    """Записать только вымышленный маркер успешного исполнения."""
    with Redis.from_url(Settings("test").redis_url) as client:
        client.set(key, "synthetic-ok", ex=60)


app.task(name="probe")(probe)
