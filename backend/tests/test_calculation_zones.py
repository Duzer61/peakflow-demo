from dataclasses import replace
from datetime import date

import pytest

from peakflow.calculations.comparison import compare
from peakflow.calculations.methods import METHODS
from peakflow.calculations.models import Change, History, Mode, Settings
from peakflow.calculations.zones import zone_bands


def test_personal_background_thresholds_match_original_zones_without_rounding() -> None:
    settings = Settings(personal=History(501), mode=History[Mode]("personal"))
    day = date(2026, 10, 29)
    band = zone_bands(day, day, day, settings)[0]
    assert (band.red_upper, band.green_lower) == (250.5, 400.8)
    for pef, zone in (
        (250, "red"),
        (251, "yellow"),
        (400, "yellow"),
        (401, "green"),
        (999, "green"),
    ):
        assert compare(pef, day, settings).zone == zone


def test_background_uses_birthday_height_mode_and_scientific_version_on_empty_dates() -> None:
    start, birthday, end = date(2026, 2, 28), date(2026, 3, 1), date(2026, 3, 4)
    settings = Settings(
        birth_date=date(2008, 2, 29),
        sex="male",
        height=History(175, (Change(date(2026, 3, 2), 159),)),
        personal=History(600),
        mode=History[Mode]("predicted", (Change(end, "personal"),)),
    )
    bands = zone_bands(start, end, end, settings)
    assert [(b.start, b.end, b.unavailable) for b in bands] == [
        (start, start, "age_outside_method"),
        (birthday, birthday, None),
        (date(2026, 3, 2), date(2026, 3, 3), "height_outside_method"),
        (end, end, None),
    ]
    basis = compare(400, birthday, settings).basis
    assert basis is not None
    assert bands[1].green_lower == pytest.approx(basis * 0.8)
    assert bands[-1].green_lower == 480
    valid = replace(
        settings, birth_date=date(1980, 1, 1), height=History(175), mode=History("predicted")
    )
    future = replace(
        METHODS[0],
        id="synthetic-zone-method",
        effective_on=birthday,
        calculate=lambda _s, _a, _h: 500.4,
    )
    changed = zone_bands(start, birthday, birthday, valid, (METHODS[0], future))
    assert len(changed) == 2
    assert changed[-1].green_lower == pytest.approx(400.32)
    assert compare(400, birthday, valid, (METHODS[0], future)).zone == "yellow"


def test_five_year_background_is_bounded_and_empty_settings_remain_neutral() -> None:
    bands = zone_bands(date(2016, 1, 1), date(2020, 12, 31), date(2020, 12, 31), Settings())
    assert len(bands) == 1
    assert bands[0].unavailable == "not_configured"
    assert bands[0].red_upper is None
    with pytest.raises(ValueError, match="range_invalid"):
        zone_bands(date(2016, 1, 1), date(2021, 1, 1), date(2021, 1, 1), Settings())
