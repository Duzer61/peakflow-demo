from datetime import date

import pytest
from pydantic import ValidationError

from peakflow.contract.models import MeasurementInput, Symptoms
from peakflow.measurements.comments import normalize_comment


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("\n" * 499 + "Z", "Z"),
        ("\n \t\n", ""),
        ("\n\nПервый\n\n\n \t\nВторой\n\n", "Первый\n\nВторой"),
        ("Первый\nВторой\nТретий", "Первый\nВторой\nТретий"),
        ("  Начало  \n\tпродолжение \n\nКонец  ", "  Начало  \n\tпродолжение \n\nКонец  "),
        ("\r\nA\r\n \t\r\n\r\nБ\r\n", "A\n\nБ"),
        ("A\rБ", "A\nБ"),
        ("🌿 é\n\n\nТекст <>&", "🌿 é\n\nТекст <>&"),
    ],
)
def test_comment_normalizes_only_empty_lines(source: str, expected: str) -> None:
    assert normalize_comment(source) == expected
    assert normalize_comment(expected) == expected


def test_raw_input_limit_is_checked_before_normalization() -> None:
    with pytest.raises(ValidationError):
        MeasurementInput(
            date=date(2026, 11, 2),
            period="am",
            pef=480,
            symptoms=Symptoms(),
            comment="\n" * 500 + "Z",
            timezone="UTC",
        )
