"""Изолированная ресурсная проба реального сохранённого задания, без вывода содержимого."""

import json
import resource
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy import create_engine

from peakflow.config import POSTGRES_STATEMENT_TIMEOUT_MS, Settings
from peakflow.reports.storage import Storage
from peakflow.reports.worker import Worker


def utc_now() -> datetime:
    """Вернуть время для job deadline/heartbeat; приложение не подменяет его данными клиента."""
    return datetime.now(UTC)


def main() -> None:
    """Принять только синтетическую схему и ID; измерить полный RR/save/render/ready."""
    schema, root, identity = sys.argv[1:]
    if not schema.startswith("auth_") or not schema[5:].isalnum():
        raise ValueError("synthetic_schema_required")
    started = time.monotonic()
    engine = create_engine(
        Settings("test").database_url,
        hide_parameters=True,
        connect_args={
            "options": f"-csearch_path={schema} -cstatement_timeout={POSTGRES_STATEMENT_TIMEOUT_MS}"
        },
    )
    try:
        Worker(engine, Storage(Path(root)), utc_now).run(UUID(identity))
    finally:
        engine.dispose()
    usage = resource.getrusage(resource.RUSAGE_SELF)
    print(
        json.dumps(
            {
                "wall_seconds": time.monotonic() - started,
                "cpu_seconds": usage.ru_utime + usage.ru_stime,
                "peak_rss_kib": usage.ru_maxrss,
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
