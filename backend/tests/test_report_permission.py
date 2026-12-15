"""Безопасная диагностика операторского UUID без воспроизведения ввода."""

import argparse
from uuid import UUID

import pytest

from peakflow.accounts.report_permission import account_uuid


def test_operator_uuid_error_does_not_echo_arbitrary_input() -> None:
    with pytest.raises(argparse.ArgumentTypeError) as error:
        account_uuid("synthetic@example.invalid")
    assert str(error.value) == "Expected account UUID"
    assert account_uuid(str(UUID(int=1))) == UUID(int=1)
