"""Публичное отображение IDN не изменяет технический адрес в модели."""

from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import UUID

import pytest

from peakflow.admin.service import target_account
from peakflow.auth.email import display_email
from peakflow.contract.admin import AdminUser
from peakflow.contract.auth_models import Profile
from peakflow.db.queries import Queries
from peakflow.errors import Rejected


def test_profile_serializes_international_domain_for_user() -> None:
    stored = "User@xn--e1afmkfd.invalid"
    profile = Profile(id=UUID(int=1), revision=1, email=stored, name=None)
    assert profile.model_dump(mode="json")["email"] == "User@пример.invalid"
    assert profile.email == stored


def test_admin_can_confirm_exact_displayed_idn_target() -> None:
    identity = UUID(int=1)
    stored_email = "User@xn--e1afmkfd.invalid"
    target = {"id": identity, "email": stored_email, "role": "user"}
    q = Mock(spec=Queries)
    q.one.return_value = target
    card = AdminUser(
        id=identity,
        email=stored_email,
        role="user",
        email_verified=True,
        created_at=datetime(2026, 11, 16, tzinfo=UTC),
        last_login_at=None,
        activity_at=None,
        measurements=0,
        measurements_added=0,
    )
    assert card.model_dump(mode="json")["email"] == "User@пример.invalid"
    assert target_account(q, identity, "User@пример.invalid") == target
    with pytest.raises(Rejected, match="admin_target_changed"):
        target_account(q, identity, "Other@пример.invalid")


@pytest.mark.parametrize(
    "address", ["user@example.invalid", "user@xn--.invalid", "user@пример.invalid"]
)
def test_display_does_not_reject_historical_or_already_readable_addresses(address: str) -> None:
    assert display_email(address) == address
