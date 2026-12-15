"""Правила паролей и единый предел памяти для Argon2 hash/verify."""

from threading import BoundedSemaphore

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from peakflow.accounts.limits import (
    PASSWORD_MAX,
    PASSWORD_MIN,
    SHORT_PASSWORD_MAX,
    SHORT_PASSWORD_MIN_DISTINCT,
)
from peakflow.auth.password_blocklist import blocklist_digest, load_blocklist

# Argon2 выделяет 64 МиБ на проверку или хеширование; общий семафор
# ограничивает число одновременных вызовов обеих операций.
ARGON2_MEMORY_KIB = 64 * 1024
ARGON2_TIME_COST = 3
ARGON2_PARALLELISM = 1
ARGON2_CONCURRENT_CALLS = 2
HASHER = PasswordHasher(
    time_cost=ARGON2_TIME_COST, memory_cost=ARGON2_MEMORY_KIB, parallelism=ARGON2_PARALLELISM
)
HASH_SLOTS = BoundedSemaphore(ARGON2_CONCURRENT_CALLS)
BLOCKLIST = load_blocklist()


class PasswordDistinctCharactersError(ValueError):
    """В коротком новом пароле недостаточно разных кодовых точек."""


def validate_password(value: str) -> None:
    """Проверить новый пароль, сохраняя исходные регистр и кодовые точки."""
    length = len(value)
    if not PASSWORD_MIN <= length <= PASSWORD_MAX or not value.strip():
        raise ValueError("password_rejected")
    if length <= SHORT_PASSWORD_MAX and len(set(value)) < SHORT_PASSWORD_MIN_DISTINCT:
        raise PasswordDistinctCharactersError
    if blocklist_digest(value) in BLOCKLIST:
        raise ValueError("password_rejected")


def password_hash(value: str) -> str:
    """
    Проверить пароль и вычислить Argon2 hash под общим лимитом памяти.

    Может ждать semaphore; вызывающий код не должен удерживать SQL locks.
    Пароль не нормализуется. Нарушение локальных правил даёт ValueError.
    """
    validate_password(value)
    # Лимит общий для hashing и verify, иначе две очереди удвоили бы расход памяти.
    with HASH_SLOTS:
        return HASHER.hash(value)


def password_matches(encoded: str, value: str) -> bool:
    """Неверный хеш/пароль не попадает в исключение вызывающего сценария."""
    with HASH_SLOTS:
        try:
            return HASHER.verify(encoded, value)
        except VerificationError, InvalidHashError:
            return False
