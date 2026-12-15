"""Закрытые env-файлы, которые оператор монтирует только нужным ролям."""

import os
import re
import stat
from functools import cache
from pathlib import Path
from typing import Final, Literal

PUBLIC_FILES = Path("/run/peakflow-private")
PUBLIC_RUNTIME: Final = "public"
POSTGRES_FILE: Final = "postgres.env"
AUTH_FILE: Final = "auth.env"
MAIL_PAYLOAD_FILE: Final = "mail-payload.env"
SMARTCAPTCHA_FILE: Final = "smartcaptcha.env"
POSTBOX_FILE: Final = "postbox.env"
POSTGRES_PASSWORD_NAME = "POSTGRES_PASSWORD"
AUTH_KEY_NAME = "PEAKFLOW_AUTH_KEY"
MAIL_PAYLOAD_KEY_NAME = "PEAKFLOW_MAIL_PAYLOAD_KEY"

# Лимит нужен до чтения, даже если по ошибке смонтирован посторонний файл.
MAX_ENV_BYTES = 8 * 1024
KEY_SIZE_BYTES = 32
HEX_KEY = re.compile(rf"[0-9a-f]{{{2 * KEY_SIZE_BYTES}}}")
ENV_VALUE = re.compile(r"[!-~]+")
# Модуль также импортирует операторский CLI под системным Python 3.12.
ENV_READ_ERRORS = (OSError, ValueError)
type RuntimeFile = Literal[
    "postgres.env", "auth.env", "mail-payload.env", "smartcaptcha.env", "postbox.env"
]


def public_runtime_selected() -> bool:
    """Распознать рабочий профиль без загрузки реквизитов других ролей."""
    return os.environ.get("PEAKFLOW_RUNTIME") == PUBLIC_RUNTIME


def read_runtime_env(name: RuntimeFile, *fields: str) -> dict[str, str]:
    """Получить только перечисленные значения из фиксированного файла роли."""
    return dict(_read_env(PUBLIC_FILES / name, fields))


@cache
def _read_env(path: Path, fields: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    """Прочитать один env-файл на процесс. Любой отказ содержит только имя файла."""
    try:
        # Проверяем тот же descriptor, который читаем. FIFO не должен задержать старт.
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as source:
            metadata = os.fstat(source.fileno())
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_uid not in {0, os.geteuid()}
                or stat.S_IMODE(metadata.st_mode) not in {0o400, 0o440, 0o600, 0o640}
            ):
                raise ValueError
            raw = source.read(MAX_ENV_BYTES + 1)
        if len(raw) > MAX_ENV_BYTES:
            raise ValueError
        values = _parse_env(raw, fields)
    except ENV_READ_ERRORS:
        raise ValueError(f"Missing or invalid runtime file: {path.name}") from None
    return tuple(values.items())


def _parse_env(raw: bytes, fields: tuple[str, ...]) -> dict[str, str]:
    """Принять буквальные ASCII-значения в формате KEY=value без подстановок."""
    values: dict[str, str] = {}
    # Разделители совпадают с построчным чтением Compose, включая CRLF.
    for record in raw.decode("ascii").split("\n"):
        line = record.removesuffix("\r")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator or key not in fields or key in values or not ENV_VALUE.fullmatch(value):
            raise ValueError
        values[key] = value
    if values.keys() != set(fields):
        raise ValueError
    return values


def runtime_hex(name: RuntimeFile, field: str) -> str:
    """Проверить формат 32 случайных байтов в hex для пароля БД или ключа."""
    value = read_runtime_env(name, field)[field]
    if not HEX_KEY.fullmatch(value) or not int(value, 16):
        raise ValueError(f"Invalid hexadecimal value in runtime file: {name}")
    return value
