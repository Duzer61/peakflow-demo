"""Формат и чтение локального списка распространённых паролей."""

from hashlib import sha256
from importlib.resources import files

DIGEST_SIZE = sha256().digest_size


def blocklist_digest(value: str) -> bytes:
    """Хешировать полное значение без учёта регистра только для поиска в списке."""
    return sha256(value.casefold().encode("utf-8")).digest()


def load_blocklist() -> frozenset[bytes]:
    """Загрузить обязательный ресурс из последовательных двоичных отпечатков."""
    data = files("peakflow.auth").joinpath("common-password-blocklist.bin").read_bytes()
    if not data or len(data) % DIGEST_SIZE:
        raise ValueError("Некорректный файл списка запрещённых паролей")
    starts = range(0, len(data), DIGEST_SIZE)
    return frozenset(data[start : start + DIGEST_SIZE] for start in starts)
