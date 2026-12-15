"""Адаптация действующих входов и привязка подтверждения к показанным основам."""

from datetime import date
from uuid import UUID

from peakflow.calculations.comparison import ActiveBasis, active_basis
from peakflow.contract import models as m
from peakflow.security.primitives import canonical, mac


def resolve(settings: m.ComparisonSettings, on: date) -> ActiveBasis:
    """Передать действующие входы серверному расчёту на местную дату."""
    mode = None if settings.mode == "none" else settings.mode
    return active_basis(
        on, mode, settings.birth_date, settings.sex, settings.height, settings.personal_pef
    )


def confirmation(
    browser: UUID,
    account: UUID,
    security: int,
    request: m.ComparisonPreviewRequest,
    previous: ActiveBasis,
    proposed: ActiveBasis,
) -> str:
    """Связать вариант с владельцем, зоной, ревизией и обеими показанными основами."""
    payload = [
        str(browser),
        str(account),
        security,
        request.expected_revision,
        request.timezone,
        request.settings.model_dump(mode="json"),
        previous.identity,
        proposed.identity,
    ]
    return mac("comparison-preview", canonical(payload)).hex()
