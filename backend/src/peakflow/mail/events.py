"""Диагностика почты без адресов, кодов, ID поручений и ошибок транспорта."""

import json
import logging
from datetime import UTC, datetime
from uuid import uuid4


def emit(code: str) -> None:
    """Записать внутренний код с новым случайным request ID."""
    logging.getLogger("peakflow.events").info(
        json.dumps(
            {
                "time": datetime.now(UTC).isoformat(),
                "component": "mail",
                "code": code,
                "request_id": str(uuid4()),
            }
        )
    )
