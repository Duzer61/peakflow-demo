"""Прежняя нормализация адреса и ключа сравнения."""

import re
import unicodedata

# Общий предел применяем к вводу, local-part — к байтам после NFC,
# домен и отдельные метки — после преобразования в ASCII.
EMAIL_INPUT_MAX_CHARS = 254
EMAIL_LOCAL_PART_MAX_BYTES = 64
EMAIL_DOMAIN_MAX_ASCII_CHARS = 253
EMAIL_DOMAIN_LABEL_MAX_CHARS = 63
# Два края метки обязаны быть буквами или цифрами.
DOMAIN_LABEL_PATTERN = rf"[a-z0-9](?:[a-z0-9-]{{0,{EMAIL_DOMAIN_LABEL_MAX_CHARS - 2}}}[a-z0-9])?"
EMAIL_LOCAL_PART_ASCII_PATTERN = r"^[\x00-\x7f]+$"


def has_ascii_local_part(value: str) -> bool:
    """Проверить пригодность части до @ для доставки без SMTPUTF8."""
    return re.fullmatch(EMAIL_LOCAL_PART_ASCII_PATTERN, value.partition("@")[0]) is not None


def display_email(value: str) -> str:
    """
    Показать IDNA-домен в Unicode, сохранив local-part и технический адрес в БД.

    Helper предназначен только для сериализации ответа. Исторический адрес
    с недекодируемой A-label возвращается без изменений; это не новая валидация.
    """
    local, separator, domain = value.rpartition("@")
    if not separator:
        return value
    try:
        readable = domain.encode("ascii").decode("idna")
    except UnicodeError:
        return value
    return f"{local}@{readable}"


def canonical_email(value: str) -> tuple[str, str]:
    """Разделить доставляемый адрес и нормализованный ключ без quoted local-part."""
    value = value.strip()
    if (
        len(value) > EMAIL_INPUT_MAX_CHARS
        or value.count("@") != 1
        or any(c.isspace() for c in value)
    ):
        raise ValueError("validation_failed")
    local, domain = value.split("@")
    local = unicodedata.normalize("NFC", local)
    if (
        not local
        or len(local.encode()) > EMAIL_LOCAL_PART_MAX_BYTES
        or local.startswith(".")
        or local.endswith(".")
    ):
        raise ValueError("validation_failed")
    if ".." in local or any(unicodedata.category(c).startswith("C") for c in value):
        raise ValueError("validation_failed")
    if any(c in '()<>[]:;\\,"' for c in local):
        raise ValueError("validation_failed")
    try:
        domain = domain.encode("idna").decode("ascii").lower()
    except UnicodeError:
        raise ValueError("validation_failed") from None
    if (
        "." not in domain
        or len(domain) > EMAIL_DOMAIN_MAX_ASCII_CHARS
        or any(not re.fullmatch(DOMAIN_LABEL_PATTERN, part) for part in domain.split("."))
    ):
        raise ValueError("validation_failed")
    return f"{local}@{domain}", f"{local.casefold()}@{domain}"
