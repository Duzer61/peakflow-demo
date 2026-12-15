"""Локальные журналы стенда только для заранее структурированных событий."""

import json
import logging
import os
import re
from datetime import UTC, datetime, timedelta
from fcntl import LOCK_EX, flock
from pathlib import Path

EVENTS = Path("/app/.local/stage-events")
RETENTION_DAYS = 7
# Один файл на роль и сутки. При всплеске новые события отбрасываются до смены суток.
DAILY_LIMIT_BYTES = 512 * 1024
BACKUP_SNAPSHOT_COMPONENT = "backup-snapshot"
BACKUP_DELETIONS_COMPONENT = "backup-deletions"
BACKUP_COMPONENTS = frozenset({BACKUP_SNAPSHOT_COMPONENT, BACKUP_DELETIONS_COMPONENT})
EVENT_ROLES = frozenset(
    {
        "api",
        "pdf-worker",
        "pdf-maintenance",
        "mail-worker",
        "mail-maintenance",
        *BACKUP_COMPONENTS,
    }
)
FIELDS = frozenset({"time", "component", "code", "request_id"})
EVENT_CODE = re.compile(r"(?:api|report|mail|backup)_[a-z_]+\Z")
EVENT_COMPONENTS = frozenset({"api", "reports", "mail", *BACKUP_COMPONENTS})
REQUEST_ID = re.compile(r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}\Z")


class StageEvents(logging.Handler):
    """Писать только канал peakflow.events, сохраняя предел на роль и сутки."""

    def __init__(self, role: str, root: Path = EVENTS) -> None:
        """Выбрать закрытый каталог роли, который переживает смену контейнера."""
        super().__init__()
        if role not in EVENT_ROLES:
            raise ValueError("unknown_event_role")
        self.directory = root / role

    def emit(self, record: logging.LogRecord) -> None:
        """Отсечь произвольные исключения и не передавать сбой записи в stderr."""
        try:
            if record.exc_info or record.stack_info:
                return
            event = json.loads(record.getMessage())
            if not isinstance(event, dict) or event.keys() != FIELDS:
                return
            if (
                event["component"] not in EVENT_COMPONENTS
                or not EVENT_CODE.fullmatch(event["code"])
                or not REQUEST_ID.fullmatch(event["request_id"])
            ):
                return
            now = datetime.now(UTC)
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            cutoff = (now.date() - timedelta(days=RETENTION_DAYS - 1)).isoformat()
            for path in self.directory.glob("????-??-??.jsonl"):
                if path.stem < cutoff:
                    path.unlink(missing_ok=True)
            event["time"] = now.isoformat()
            data = (json.dumps(event, separators=(",", ":")) + "\n").encode()
            output = self.directory / f"{now.date()}.jsonl"
            with output.open("ab") as stream:
                # Родитель и prefork child могут писать одновременно.
                flock(stream, LOCK_EX)
                if os.fstat(stream.fileno()).st_size + len(data) <= DAILY_LIMIT_BYTES:
                    stream.write(data)
        except (OSError, TypeError, ValueError) as _error:
            pass


def configure_stage_events(role: str) -> None:
    """Подключить отдельный handler; stdout библиотек не становится журналом."""
    logger = logging.getLogger("peakflow.events")
    if not logger.handlers:
        logger.addHandler(StageEvents(role))
    logger.setLevel(logging.INFO)
    logger.propagate = False
