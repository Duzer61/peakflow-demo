"""Токены, канонический JSON и MAC; local-key только для синтетических профилей."""

import hashlib
import hmac
import json
import secrets
from typing import Any

from peakflow.runtime_files import AUTH_FILE, AUTH_KEY_NAME, public_runtime_selected, runtime_hex

# Фиктивный ключ сохраняет форматы development, test и stage.
LOCAL_KEY = hashlib.sha256(b"peakflow-local-synthetic-stage3-not-for-production").digest()
LOCAL_KEY_ID = "local-1"
PUBLIC_AUTH_KEY_ID = "public-auth-1"


def auth_key() -> bytes:
    """Вернуть ключ HMAC текущего процесса. Рабочий профиль требует auth.env."""
    if public_runtime_selected():
        return bytes.fromhex(runtime_hex(AUTH_FILE, AUTH_KEY_NAME))
    return LOCAL_KEY


def auth_key_id() -> str:
    """Отделить verifier и permit рабочего профиля от синтетического формата."""
    return PUBLIC_AUTH_KEY_ID if public_runtime_selected() else LOCAL_KEY_ID


def token() -> str:
    """Создать непрозрачное случайное полномочие."""
    return secrets.token_urlsafe(32)


def digest(value: str) -> bytes:
    """Хеш высокоэнтропийного непрозрачного токена."""
    return hashlib.sha256(value.encode()).digest()


def mac(purpose: str, value: str) -> bytes:
    """Разделить назначения ключевого проверочного значения."""
    return hmac.digest(auth_key(), (purpose + "\0" + value).encode(), "sha256")


def canonical(value: Any) -> str:
    """Стабильное представление semantic payload, никогда не журналируется."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
