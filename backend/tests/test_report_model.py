from datetime import UTC, date, datetime
from uuid import UUID

import pytest
from pydantic import ValidationError

from peakflow.calculations.models import Measurement, Settings
from peakflow.calculations.summaries import calculate
from peakflow.calculations.zones import zone_bands
from peakflow.contract.common import DateRange
from peakflow.reports.model import (
    FixedContext,
    FixedRange,
    ReportModel,
    ReportParameters,
    prepare,
    segments,
)


def sample_model(
    language: str = "ru",
    comment: str = "Полный текст <b>& 🌿 é",
    *,
    include_comments: bool = True,
) -> ReportModel:
    start = date(2026, 10, 1)
    period = DateRange(start=start, end=start, timezone="Europe/Moscow")
    parameters = ReportParameters.model_validate(
        {
            "range": period,
            "language": language,
            "name": "Тест <i>",
            "detail": "days",
            "include_comments": include_comments,
        }
    )
    settings = Settings()
    calculated = calculate(
        [Measurement(UUID(int=1), start, "am", 460, comment=comment)],
        settings,
        start,
        start,
        start,
        "days",
    )
    context = FixedContext(
        range=FixedRange.model_validate(period.model_dump()),
        measurements_revision=1,
        comparison_revision=0,
        calculation_version=calculated.calculation_version,
    )
    return prepare(
        parameters,
        datetime(2026, 10, 2, tzinfo=UTC),
        context,
        settings,
        calculated,
        zone_bands(start, start, start, settings),
    )


@pytest.mark.parametrize(
    ("size", "limit", "expected"),
    [
        (31, 31, [31]),
        (32, 31, [16, 16]),
        (90, 31, [30, 30, 30]),
        (13, 12, [7, 6]),
        (12, 12, [12]),
        (0, 31, []),
    ],
)
def test_balanced_segments_keep_every_group(size: int, limit: int, expected: list[int]) -> None:
    result = segments(tuple(range(size)), limit)
    assert list(map(len, result)) == expected
    assert tuple(item for part in result for item in part) == tuple(range(size))


def test_model_roundtrip_keeps_source_and_fixed_values() -> None:
    model = sample_model()
    saved = model.model_dump_json()
    restored = ReportModel.model_validate_json(saved)
    assert restored == model
    assert restored.calculated.entries[0].measurement.comment == "Полный текст <b>& 🌿 é"
    assert restored.calculated.entries[0].comparison.unavailable == "not_configured"
    assert restored.calculated.statistics.average.display == 460
    with pytest.raises(ValidationError):
        ReportModel.model_validate_json(saved.replace('"format_version":1', '"format_version":2'))


def test_report_fixes_actual_chart_appearance() -> None:
    from peakflow.contract.reports import ReportParameters

    base = sample_model()
    parameters = ReportParameters.model_validate(
        base.parameters.model_dump() | {"appearance": "bars"}
    )
    assert parameters.appearance == "bars"


def test_version_one_payload_without_current_basis_fields_still_loads() -> None:
    model = sample_model()
    payload = model.model_dump(mode="json")
    del payload["comparison"]
    del payload["context"]["basis_id"]
    assert ReportModel.model_validate(payload) == model
