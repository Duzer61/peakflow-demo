"""Изолированный настоящий Celery prefork почты, без development-БД/реальной почты."""

import sys
from datetime import UTC, datetime
from uuid import UUID

from celery import Celery, Task  # type: ignore[import-untyped]
from sqlalchemy import create_engine

from peakflow.config import POSTGRES_STATEMENT_TIMEOUT_MS, Settings
from peakflow.mail.limits import ATTEMPT_SECONDS
from peakflow.mail.transport import send
from peakflow.mail.worker import Worker


class SyntheticMail(Task):  # type: ignore[misc]
    """Владеть только синтетическими именем схемы/часами; Engine создать после fork."""

    name = "synthetic.mail"

    def __init__(self, schema: str, now: str) -> None:
        self.schema, self.now = schema, datetime.fromisoformat(now)

    def run(self, identity: str) -> None:
        engine = create_engine(
            Settings("test").database_url,
            hide_parameters=True,
            connect_args={
                "options": (
                    f"-csearch_path={self.schema} "
                    f"-cstatement_timeout={POSTGRES_STATEMENT_TIMEOUT_MS}"
                )
            },
        )
        try:
            Worker(engine, send, lambda: self.now).run(UUID(identity))
        finally:
            engine.dispose()


def utc_now() -> datetime:
    return datetime.now(UTC)


def main() -> None:
    schema, now, queue = sys.argv[1:]
    if not schema.startswith("auth_") or not schema[5:].isalnum():
        raise ValueError("synthetic_schema_required")
    app = Celery("mail-probe", broker=Settings("test").redis_url, backend=None)
    app.conf.update(
        task_ignore_result=True,
        task_serializer="json",
        accept_content=["json"],
        worker_concurrency=1,
        worker_prefetch_multiplier=1,
        task_acks_late=True,
        task_soft_time_limit=25,
        task_time_limit=ATTEMPT_SECONDS,
    )
    app.register_task(SyntheticMail(schema, now))
    app.worker_main(
        [
            "worker",
            "--pool=prefork",
            "--concurrency=1",
            "--loglevel=WARNING",
            "--without-gossip",
            "--without-mingle",
            "--without-heartbeat",
            "-Q",
            queue,
        ]
    )


if __name__ == "__main__":
    main()
