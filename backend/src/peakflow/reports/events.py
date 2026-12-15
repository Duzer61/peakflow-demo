"""Минимальные служебные события без job/owner/имени/дневника и исключений."""

import json
import logging
from datetime import UTC, datetime
from uuid import UUID, uuid4


def emit(code: str, request_id: UUID | None = None) -> None:
    """Записать только внутренний код и новый случайный request ID, без payload."""
    logging.getLogger("peakflow.events").info(
        json.dumps(
            {
                "time": datetime.now(UTC).isoformat(),
                "component": "reports",
                "code": code,
                "request_id": str(request_id or uuid4()),
            },
            separators=(",", ":"),
        )
    )
