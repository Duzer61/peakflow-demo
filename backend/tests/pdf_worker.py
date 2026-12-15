"""Изолированный настоящий Celery prefork для E2E, без development-БД/реальной почты."""

import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from celery import Celery, Task  # type: ignore[import-untyped]
from sqlalchemy import create_engine

from peakflow.config import POSTGRES_STATEMENT_TIMEOUT_MS, Settings
from peakflow.reports.limits import REPORT_HARD_LIMIT_SECONDS, REPORT_SOFT_LIMIT_SECONDS
from peakflow.reports.storage import Storage
from peakflow.reports.worker import Worker


class SyntheticPDF(Task):  # type: ignore[misc]
    """Владеть только синтетическими именем схемы/каталогом; Engine создать после fork."""

    name = "synthetic.report"

    def __init__(self, schema: str, root: Path) -> None:
        self.schema, self.root = schema, root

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
            Worker(engine, Storage(self.root), utc_now).run(UUID(identity))
        finally:
            engine.dispose()


def utc_now() -> datetime:
    return datetime.now(UTC)


def main() -> None:
    schema, root, queue = sys.argv[1:]
    if not schema.startswith("e2e_") or not schema[4:].isalnum():
        raise ValueError("synthetic_schema_required")
    app = Celery("pdf-e2e", broker=Settings("test").redis_url, backend=None)
    app.conf.update(
        task_ignore_result=True,
        task_serializer="json",
        accept_content=["json"],
        worker_concurrency=1,
        worker_prefetch_multiplier=1,
        task_acks_late=True,
        task_soft_time_limit=REPORT_SOFT_LIMIT_SECONDS,
        task_time_limit=REPORT_HARD_LIMIT_SECONDS,
    )
    app.register_task(SyntheticPDF(schema, Path(root)))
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
