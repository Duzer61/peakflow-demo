"""Редакции документов и проверка подтверждений при регистрации."""

from collections.abc import Mapping
from typing import Any, Final

from peakflow.errors import Rejected

# При изменении любой языковой версии документа обновляется его общая редакция.
# Генератор контракта передаёт этот набор в ту же веб-сборку, что и тексты RU/EN.
DOCUMENT_VERSIONS: Final[Mapping[str, str]] = {
    "terms_version": "2026-11-27-draft.4",
    "privacy_version": "2026-11-27-draft.7",
    "consent_version": "2026-11-27-draft.6",
}


def has_current_documents(values: Mapping[Any, Any]) -> bool:
    """Сверить все редакции из формы или незавершённой заявки."""
    return all(values.get(key) == version for key, version in DOCUMENT_VERSIONS.items())


def require_confirmation(confirmation: Mapping[str, Any] | None) -> None:
    """Потребовать обе отметки и действующие редакции до побочных эффектов."""
    if (
        confirmation is None
        or confirmation.get("terms_accepted") is not True
        or confirmation.get("data_consent_given") is not True
    ):
        raise Rejected("registration_confirmation_required")
    if not has_current_documents(confirmation):
        raise Rejected("registration_documents_changed")
