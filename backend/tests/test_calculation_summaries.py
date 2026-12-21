from dataclasses import FrozenInstanceError, replace
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

import pytest

from peakflow.calculations.models import (
    Change,
    History,
    Measurement,
    Mode,
    Period,
    Settings,
    Symptoms,
)
from peakflow.calculations.summaries import calculate

TODAY = date(2026, 10, 29)
START = date(2026, 1, 1)


def row(day: date, pef: int, period: Period = "am", comment: str = "") -> Measurement:
    return Measurement(
        UUID(int=day.toordinal() * 2 + (period == "pm")),
        day,
        period,
        pef,
        Symptoms(cough=True),
        comment,
    )


def test_weighted_statistics_and_daily_parts_keep_their_original_zones() -> None:
    source = (row(START, 100), row(START, 500, "pm"), row(START + timedelta(days=1), 300))
    settings = Settings(personal=History(500), mode=History[Mode]("personal"))
    result = calculate(source, settings, START, START + timedelta(days=1), TODAY, "days")
    stats = result.statistics
    assert stats.average.value == 300
    assert stats.average.display == 300
    assert stats.maximum == 500
    assert stats.average_am.value == 200
    assert stats.average_pm.value == 500
    assert stats.coverage.count == 3
    assert stats.coverage.expected == 4
    assert stats.coverage.display == "75%"
    assert stats.complete_days == 1
    assert (stats.counts.red, stats.counts.yellow, stats.counts.green) == (1, 1, 1)
    point = result.points[0]
    assert point.am is not None and point.pm is not None
    assert (point.am.comparison.zone, point.pm.comparison.zone) == ("red", "green")
    assert point.mean.value == 300  # Жёлтая зона среднего нигде не назначается.
    assert result.entries[0].measurement is source[0]
    assert result.points[1].pm is None


def test_average_is_of_source_records_not_of_day_averages() -> None:
    source = (row(START, 100), row(START, 200, "pm"), row(START + timedelta(days=1), 600))
    result = calculate(source, Settings(), START, START + timedelta(days=1), TODAY, "days")
    assert result.statistics.average.value == 300  # Среднее дневных было бы 375.
    assert result.points[0].mean.value == 150
    assert result.points[1].mean.value == 600


def test_summary_threshold_uses_exact_ratio_and_retains_daily_values_and_maximum() -> None:
    source = tuple(row(START + timedelta(days=i), 461) for i in range(249))
    end = START + timedelta(days=249)
    today = end
    result = calculate(source, Settings(), START, end, today, "days")
    assert result.statistics.coverage.display == "<50%"
    assert not result.statistics.coverage.sufficient
    assert result.statistics.average.value is None
    assert result.statistics.average_am.value is None
    assert result.statistics.maximum == 461
    assert result.points[0].mean.value == 461
    assert result.points[-1].mean.value is None
    full = calculate((*source, row(end, 460)), Settings(), START, end, today)
    assert full.statistics.coverage.sufficient
    assert full.statistics.average.value == pytest.approx(460.996)
    assert full.statistics.average.display == 461


def test_empty_range_has_gaps_not_zero_pef_and_neutral_is_not_missing() -> None:
    result = calculate([], Settings(), START, START + timedelta(days=1), TODAY)
    assert result.detail == "periods"
    assert len(result.points) == 4
    assert all(point.mean.value is None and point.coverage.count == 0 for point in result.points)
    assert result.statistics.average.value is None and result.statistics.maximum is None
    assert result.statistics.coverage.percent == 0
    assert result.entries == ()
    existing = calculate([row(START, 400)], Settings(), START, START, TODAY, "days")
    point = existing.points[0]
    assert point.am is not None and point.am.comparison.unavailable == "not_configured"
    assert point.pm is None and point.counts.without_comparison == 1
    assert point.mean.value == 400


def test_partial_months_use_intersection_and_today_without_an_extra_minimum() -> None:
    start, end = date(2026, 1, 31), date(2026, 2, 2)
    result = calculate([row(start, 460), row(end, 461)], Settings(), start, end, end, "months")
    january, february = result.points
    assert (january.start, january.end, january.coverage.expected) == (start, start, 2)
    assert january.mean.value == 460
    assert (february.start, february.end, february.coverage.expected) == (date(2026, 2, 1), end, 4)
    assert february.mean.value is None
    assert february.coverage.display == "25%"
    assert result.statistics.average.value is None  # 2/6, не 2/3.
    first_two = calculate(
        [row(date(2026, 2, 1), 460), row(date(2026, 2, 1), 461, "pm"), row(end, 461)],
        Settings(),
        date(2026, 2, 1),
        end,
        end,
        "months",
    )
    assert first_two.points[0].mean.value == pytest.approx(460 + 2 / 3)
    assert first_two.points[0].mean.display == 461
    assert first_two.points[0].coverage.expected == 4


def test_monthly_shares_count_each_record_with_its_own_basis_and_no_gaps() -> None:
    settings = Settings(
        personal=History(500, (Change(date(2026, 1, 2), 999),)), mode=History[Mode]("personal")
    )
    result = calculate(
        [row(START, 400), row(date(2026, 1, 2), 400)],
        settings,
        START,
        date(2026, 1, 2),
        TODAY,
        "months",
    )
    point = result.points[0]
    assert point.mean.value == 400
    assert (point.counts.red, point.counts.green) == (1, 1)
    assert [(s.count, s.fraction, s.display) for s in point.shares] == [
        (1, 0.5, "50%"),
        (0, 0, "0%"),
        (1, 0.5, "50%"),
        (0, 0, "0%"),
    ]
    assert point.am is None and point.pm is None  # Это не одно измерение месяца.
    neutral = calculate([row(START, 400)], Settings(), START, START, TODAY, "months")
    assert neutral.points[0].shares[-1].fraction == 1
    empty = calculate([], Settings(), START, START, TODAY, "months")
    assert empty.points[0].shares == ()  # Неопределённый знаменатель не выдаёт фиктивные доли.


@pytest.mark.parametrize(
    ("days", "detail"), [(7, "periods"), (8, "days"), (90, "days"), (91, "months")]
)
def test_auto_detail_boundaries(days: int, detail: str) -> None:
    result = calculate([], Settings(), START, START + timedelta(days=days - 1), TODAY)
    assert result.detail == detail


def test_explicit_daily_detail_survives_entering_a_short_month_intersection() -> None:
    assert calculate([], Settings(), START, START, TODAY, "days").detail == "days"


def test_maximum_range_preserves_every_unicode_comment_without_logging(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    start, end = date(2020, 1, 1), date(2024, 12, 31)
    comment = "Искусственный-маркер\n😀e\u0301" + "字" * (
        500 - len("Искусственный-маркер\n😀e\u0301")
    )
    source = tuple(
        row(start + timedelta(days=d), 460 + (p == "pm"), p, comment)
        for d in range(1827)
        for p in ("am", "pm")
    )
    result = calculate(tuple(reversed(source)), Settings(), start, end, TODAY, "days")
    assert len(result.entries) == 3654 and len(result.points) == 1827
    assert result.statistics.coverage.expected == 3654
    assert result.statistics.coverage.display == "100%"
    assert result.statistics.complete_days == 1827
    assert result.statistics.average.value == 460.5 and result.statistics.average.display == 461
    assert tuple(e.measurement for e in result.entries) == source
    assert sum(len(e.measurement.comment) for e in result.entries) == 1827000
    assert not hasattr(result.points[0].am, "comment")
    assert "Искусственный-маркер" not in repr(result)
    assert "Искусственный-маркер" not in repr(result.entries[0].measurement)
    assert capsys.readouterr() == ("", "") and not caplog.records
    with pytest.raises(FrozenInstanceError):
        result.entries[0].measurement.pef = 10  # type: ignore[misc]


def test_invalid_slots_dates_values_and_comments_are_rejected_without_echoing_input() -> None:
    measurement = row(START, 460)
    with pytest.raises(ValueError, match="measurement_slot_duplicate"):
        calculate(
            [measurement, replace(measurement, id=UUID(int=100))], Settings(), START, START, TODAY
        )
    with pytest.raises(ValueError, match="measurement_outside_range"):
        calculate([measurement], Settings(), START + timedelta(days=1), TODAY, TODAY)
    with pytest.raises(ValueError, match="measurement_id_duplicate"):
        calculate([measurement, replace(measurement, period="pm")], Settings(), START, START, TODAY)
    with pytest.raises(ValueError, match="range_invalid"):
        calculate([], Settings(), START, TODAY + timedelta(days=1), TODAY)
    for pef in (0, -1, 1000, True, 1.5):
        with pytest.raises(ValueError, match="integer_outside_limits"):
            replace(measurement, pef=pef)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="measurement_invalid"):
        replace(measurement, date=date(2009, 12, 31))
    marker = "Synthetic-private-comment" * 30
    with pytest.raises(ValueError) as error:
        replace(measurement, comment=marker)
    assert marker not in str(error.value)


def test_symptoms_and_general_parameter_corrections_do_not_change_raw_statistics() -> None:
    source = [row(START, 400), row(START, 500, "pm")]
    predicted = Settings(
        birth_date=date(1980, 1, 1),
        sex="male",
        height=History(175),
        mode=History[Mode]("predicted"),
    )
    original = calculate(source, predicted, START, START, TODAY, "days")
    corrected = calculate(
        [replace(m, symptoms=Symptoms()) for m in source],
        replace(predicted, sex="female", birth_date=date(1990, 1, 1)),
        START,
        START,
        TODAY,
        "days",
    )
    assert original.statistics.average == corrected.statistics.average
    assert original.statistics.maximum == corrected.statistics.maximum
    assert original.statistics.coverage == corrected.statistics.coverage
    assert original.entries[0].comparison.basis != corrected.entries[0].comparison.basis
    no_symptoms = calculate(
        [replace(m, symptoms=Symptoms()) for m in source], predicted, START, START, TODAY, "days"
    )
    assert [e.comparison for e in no_symptoms.entries] == [e.comparison for e in original.entries]


def test_range_version_and_method_metadata_are_shared_between_presentations() -> None:
    source = [row(START, 400), row(START, 500, "pm")]
    daily = calculate(source, Settings(), START, START, TODAY, "days")
    monthly = calculate(source, Settings(), START, START, TODAY, "months")
    assert daily.entries == monthly.entries
    assert daily.statistics == monthly.statistics
    assert daily.calculation_version == monthly.calculation_version
    assert daily.methods == monthly.methods
    assert daily.methods[0].id == "nunn-gregg-1989-wright-eu-1"


@pytest.mark.parametrize(
    ("days", "preference", "expected"),
    [
        (7, "auto", "periods"),
        (8, "auto", "periods"),
        (10, "days", "periods"),
        (11, "days", "periods"),
        (14, "auto", "periods"),
        (15, "auto", "days"),
        (14, "days", "periods"),
        (15, "days", "days"),
        (30, "auto", "days"),
        (31, "months", "months"),
        (90, "auto", "days"),
        (91, "auto", "months"),
    ],
)
def test_current_grouping_boundaries(
    days: int, preference: Literal["auto", "days", "months"], expected: str
) -> None:
    from peakflow.calculations.comparison import active_basis

    end = START + timedelta(days=days - 1)
    basis = active_basis(end, None, None, None, None, None)
    assert calculate([], basis, START, end, end, preference).detail == expected
