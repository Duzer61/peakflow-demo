from datetime import UTC, date, datetime
from fractions import Fraction

import pytest

from peakflow.calculations.calendar import (
    full_years,
    local_today,
    range_end_limit,
    validate_range,
)
from peakflow.calculations.formatting import coverage_display, half_up, share_display


@pytest.mark.parametrize(
    ("on", "expected"),
    [(date(2026, 2, 28), 17), (date(2026, 3, 1), 18), (date(2028, 2, 29), 20)],
)
def test_leap_day_birthday(on: date, expected: int) -> None:
    assert full_years(date(2008, 2, 29), on) == expected


def test_gregorian_centuries_and_ordinary_birthday() -> None:
    assert full_years(date(1896, 2, 29), date(1900, 2, 28)) == 3
    assert full_years(date(1996, 2, 29), date(2000, 2, 29)) == 4
    assert full_years(date(2096, 2, 29), date(2100, 2, 28)) == 3
    assert full_years(date(1986, 10, 30), date(2026, 10, 29)) == 39
    with pytest.raises(ValueError, match="birth_date_after_measurement"):
        full_years(date(2027, 1, 1), date(2026, 1, 1))


def test_calendar_five_years_is_inclusive_and_bounded() -> None:
    assert range_end_limit(date(2024, 2, 29)) == date(2029, 2, 28)
    assert range_end_limit(date(2020, 1, 1)) == date(2024, 12, 31)
    assert (range_end_limit(date(2020, 1, 1)) - date(2020, 1, 1)).days + 1 == 1827
    validate_range(date(2024, 2, 29), date(2029, 2, 28), date(2029, 2, 28))
    validate_range(date(2010, 1, 1), date(2010, 1, 1), date(2026, 1, 1))
    for start, end in (
        (date(2024, 2, 29), date(2029, 3, 1)),
        (date(2020, 1, 1), date(2025, 1, 1)),
        (date(2009, 12, 31), date(2010, 1, 1)),
        (date(2026, 1, 2), date(2026, 1, 1)),
        (date(2026, 1, 1), date(2030, 1, 1)),
    ):
        with pytest.raises(ValueError, match="range_invalid"):
            validate_range(start, end, date(2029, 2, 28))


def test_iana_midnight_dst_and_no_silent_timezone_fallback() -> None:
    moment = datetime(2026, 10, 29, 21, 30, tzinfo=UTC)
    assert local_today(moment, "Europe/Moscow") == date(2026, 10, 30)
    assert local_today(moment, "America/New_York") == date(2026, 10, 29)
    assert local_today(datetime(2026, 3, 8, 7, tzinfo=UTC), "America/New_York") == date(2026, 3, 8)
    for zone in ("Unknown/Zone", "../UTC", ""):
        with pytest.raises(ValueError, match="timezone_unknown"):
            local_today(moment, zone)
    with pytest.raises(ValueError, match="server_time_naive"):
        local_today(datetime(2026, 1, 1), "UTC")


@pytest.mark.parametrize(
    ("value", "expected"),
    [(Fraction(1841, 4), 460), (Fraction(921, 2), 461), (Fraction(1, 2), 1)],
)
def test_half_up_without_bankers_rounding(value: Fraction, expected: int) -> None:
    assert half_up(value) == expected


@pytest.mark.parametrize(
    ("count", "expected", "display"),
    [
        (29, 60, "48%"),
        (249, 500, "<50%"),
        (30, 60, "50%"),
        (729, 730, "<100%"),
        (1, 730, "<1%"),
        (0, 730, "0%"),
        (730, 730, "100%"),
    ],
)
def test_coverage_boundary_labels(count: int, expected: int, display: str) -> None:
    assert coverage_display(count, expected) == display


def test_independent_monthly_shares_can_sum_to_99_or_102() -> None:
    assert [share_display(20, 60)] * 3 == ["≈33%"] * 3
    assert [share_display(n, 56) for n in (7, 7, 7, 35)] == ["≈13%"] * 3 + ["≈63%"]
    assert share_display(0, 60) == "0%"
    assert share_display(60, 60) == "100%"
