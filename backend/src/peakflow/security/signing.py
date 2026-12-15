"""Совместимый подписанный контейнер без знания предметного назначения."""

import base64
import hmac
import json
from typing import Any

from peakflow.security.primitives import canonical, mac

# Историческое назначение MAC общее для permit и cursor и входит в подпись.
SIGNED_CONTAINER_PURPOSE = "permit"


def sign(value: dict[str, Any]) -> str:
    """MAC канонического JSON с версией и key_id внутри."""
    body = base64.urlsafe_b64encode(canonical(value).encode()).decode().rstrip("=")
    return body + "." + mac(SIGNED_CONTAINER_PURPOSE, body).hex()


def unsign(value: str) -> dict[str, Any]:
    """Отклонить подделку до использования содержимого."""
    try:
        body, signature = value.split(".")
        if not hmac.compare_digest(mac(SIGNED_CONTAINER_PURPOSE, body).hex(), signature):
            raise ValueError
        result: Any = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if not isinstance(result, dict):
            raise ValueError
        return result
    except ValueError, UnicodeError:
        raise ValueError("operation_expired") from None
