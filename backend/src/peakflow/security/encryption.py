"""Прежний AEAD-конверт: nonce, ciphertext и tag, с внешним identity."""

import json
import secrets
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from peakflow.runtime_files import (
    MAIL_PAYLOAD_FILE,
    MAIL_PAYLOAD_KEY_NAME,
    public_runtime_selected,
    runtime_hex,
)
from peakflow.security.primitives import LOCAL_KEY, LOCAL_KEY_ID, canonical

# Первые 12 байт хранимого конверта принадлежат nonce AES-GCM.
NONCE_SIZE_BYTES = 12
PUBLIC_MAIL_KEY_ID = "public-mail-1"


def mail_payload_key() -> bytes:
    """Потребовать отдельный ключ почтового payload в рабочем профиле."""
    if public_runtime_selected():
        return bytes.fromhex(runtime_hex(MAIL_PAYLOAD_FILE, MAIL_PAYLOAD_KEY_NAME))
    return LOCAL_KEY


def mail_payload_key_id() -> str:
    """Вернуть идентификатор формата, записываемый вместе с шифротекстом."""
    return PUBLIC_MAIL_KEY_ID if public_runtime_selected() else LOCAL_KEY_ID


def encrypt(value: dict[str, Any], identity: str) -> bytes:
    """Зашифровать AEAD payload ключом текущего профиля с привязкой к identity."""
    nonce = secrets.token_bytes(NONCE_SIZE_BYTES)
    return nonce + AESGCM(mail_payload_key()).encrypt(
        nonce, canonical(value).encode(), identity.encode()
    )


def decrypt(value: bytes, identity: str, *, key_id: str | None = None) -> dict[str, Any]:
    """Расшифровать AEAD-конверт текущего профиля с тем же identity."""
    if key_id is not None and key_id != mail_payload_key_id():
        raise ValueError("Unrecognized mail payload key")
    result: dict[str, Any] = json.loads(
        AESGCM(mail_payload_key()).decrypt(
            value[:NONCE_SIZE_BYTES], value[NONCE_SIZE_BYTES:], identity.encode()
        )
    )
    return result
