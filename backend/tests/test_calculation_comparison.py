from dataclasses import replace
from datetime import date

import pytest

from peakflow.calculations.comparison import compare
from peakflow.calculations.methods import METHODS, calculation_version, method_on, nunn_gregg_eu
from peakflow.calculations.models import Change, History, Mode, Settings, Sex

ON = date(2026, 10, 29)


@pytest.mark.parametrize(
    ("sex", "age", "height", "expected"),
    [
        ("male", 40, 175, 633.181),
        ("female", 40, 167, 439.393),
        ("male", 20, 160, 540.499),
        ("female", 60, 160, 385.151),
    ],
)
def test_independent_documented_formula_controls(
    sex: Sex, age: int, height: int, expected: float
) -> None:
    # Контрольные числа зафиксированы до реализации в medical-background §3.3.
    assert nunn_gregg_eu(sex, age, height) == pytest.approx(expected, abs=0.0005, rel=0)


@pytest.mark.parametrize(
    ("pef", "display", "zone"),
    [
        (249, "<50%", "red"),
        (250, "50%", "yellow"),
        (399, "<80%", "yellow"),
        (400, "80%", "green"),
        (600, "120%", "green"),
        (252, "50%", "yellow"),
        (253, "51%", "yellow"),
    ],
)
def test_personal_thresholds_precede_rounding(pef: int, display: str, zone: str) -> None:
    settings = Settings(personal=History(500), mode=History[Mode]("personal"))
    result = compare(pef, ON, settings)
    assert (result.percent_display, result.zone) == (display, zone)
    assert result.percent == pef / 5
    assert result.basis == 500
    assert result.basis_display == "500"
    assert result.method_version is None
    assert settings.personal.base == 500  # >100% не меняет личную основу.


def predicted(
    *,
    birth_date: date | None = date(1986, 10, 29),
    sex: Sex | None = "male",
    height: History[int] | None = None,
    personal: History[int] | None = None,
    mode: History[Mode] | None = None,
) -> Settings:
    return Settings(
        birth_date=birth_date,
        sex=sex,
        height=height if height is not None else History(175),
        personal=personal if personal is not None else History(),
        mode=mode if mode is not None else History("predicted"),
    )


def test_predicted_basis_is_not_rounded_before_zone_or_percent() -> None:
    result = compare(348, ON, predicted())
    assert result.basis == pytest.approx(633.181, abs=0.0005)
    assert result.basis_display == "≈633"
    assert result.percent == pytest.approx(54.9605, abs=0.0001)
    assert result.percent_display == "55%"  # От 633 было бы 54.9763, тоже не исходный процент.
    # Подмена на 500.4 проверяет границу: округлённая основа 500 дала бы зелёный.
    method = replace(METHODS[0], calculate=lambda _s, _a, _h: 500.4)
    edge = compare(400, ON, predicted(), (method,))
    assert (edge.zone, edge.percent_display) == ("yellow", "<80%")


def test_missing_comparison_and_parameters_are_not_zeroes() -> None:
    assert compare(400, ON, Settings()).unavailable == "not_configured"
    for settings in (
        Settings(mode=History[Mode]("personal")),
        predicted(birth_date=None),
        predicted(sex=None),
        predicted(height=History[int]()),
    ):
        result = compare(400, ON, settings)
        assert result.unavailable == "parameters_missing"
        assert (result.basis, result.percent, result.percent_display, result.zone) == (None,) * 4
    personal = Settings(personal=History(600), mode=History[Mode]("personal"))
    assert compare(480, ON, personal).zone == "green"  # Пол/рост/возраст не нужны.


@pytest.mark.parametrize(
    ("birth", "height", "sex", "reason"),
    [
        (date(2008, 10, 30), 175, "male", "age_outside_method"),
        (date(1940, 10, 29), 175, "male", "age_outside_method"),
        (date(2027, 1, 1), 175, "male", "age_outside_method"),
        (date(1986, 1, 1), 159, "male", "height_outside_method"),
        (date(1986, 1, 1), 191, "male", "height_outside_method"),
        (date(1986, 1, 1), 151, "female", "height_outside_method"),
        (date(1986, 1, 1), 184, "female", "height_outside_method"),
    ],
)
def test_inapplicable_parameters_keep_the_diary_available(
    birth: date, height: int, sex: Sex, reason: str
) -> None:
    result = compare(400, ON, predicted(birth_date=birth, height=History(height), sex=sex))
    assert result.unavailable == reason
    assert result.basis is None


@pytest.mark.parametrize(
    ("sex", "height"), [("male", 160), ("male", 190), ("female", 152), ("female", 183)]
)
@pytest.mark.parametrize("age", [18, 85])
def test_method_applicability_includes_endpoints(sex: Sex, height: int, age: int) -> None:
    result = compare(
        400, ON, predicted(birth_date=date(ON.year - age, 10, 29), sex=sex, height=History(height))
    )
    assert result.unavailable is None


def test_independent_histories_use_inclusive_dates_and_explicit_base() -> None:
    settings = Settings(
        birth_date=date(1986, 1, 1),
        sex="male",
        height=History(175, (Change(date(2026, 7, 1), 180), Change(date(2026, 4, 1), 170))),
        personal=History(600, (Change(date(2026, 6, 1), 620),)),
        mode=History[Mode]("personal", (Change(date(2026, 8, 1), "predicted"),)),
    )
    assert compare(480, date(2010, 1, 1), settings).basis == 600
    assert compare(480, date(2026, 5, 31), settings).basis == 600
    assert compare(480, date(2026, 6, 1), settings).basis == 620
    assert settings.height.at(date(2026, 4, 1)) == 170
    assert settings.height.at(date(2026, 7, 1)) == 180
    assert compare(480, date(2026, 8, 1), settings).mode == "predicted"
    # Независимая арифметика Decimal, 50 знаков: 643.743559879828367...
    assert compare(480, date(2026, 8, 1), settings).basis == pytest.approx(643.743560, abs=0.000001)
    with pytest.raises(ValueError, match="history_base_missing"):
        History[int](None, (Change(ON, 600),))
    with pytest.raises(ValueError, match="history_date_duplicate"):
        History(600, (Change(ON, 620), Change(ON, 630)))


def test_global_birth_and_sex_corrections_only_change_predicted_results() -> None:
    settings = predicted(
        personal=History(600),
        mode=History[Mode]("personal", (Change(date(2026, 1, 1), "predicted"),)),
    )
    corrected = replace(settings, sex="female", birth_date=date(1980, 1, 1))
    assert compare(480, date(2025, 1, 1), settings) == compare(480, date(2025, 1, 1), corrected)
    assert compare(480, ON, settings).basis != compare(480, ON, corrected).basis


def test_scientific_versions_follow_record_date_and_corrections_change_content_version() -> None:
    initial = METHODS[0]
    future = replace(
        initial,
        id="synthetic-future",
        effective_on=date(2027, 1, 1),
        calculate=lambda _s, _a, _h: 700,
    )
    catalog = (initial, future)
    assert method_on(ON, catalog) == initial
    assert method_on(date(2027, 1, 1), catalog) == future
    assert compare(400, ON, predicted(), catalog) == compare(400, ON, predicted())
    assert compare(400, date(2027, 1, 1), predicted(), catalog).basis == 700
    before = calculation_version(date(2026, 1, 1), ON)
    assert calculation_version(date(2026, 1, 1), ON, catalog) == before
    assert calculation_version(ON, date(2027, 1, 1), catalog) != before
    corrected = replace(initial, implementation_revision="2")
    assert calculation_version(date(2026, 1, 1), ON, (corrected,)) != before
    assert corrected.id == initial.id
    assert initial.sources
    repaired = replace(initial, implementation_revision="2", calculate=lambda _s, _a, _h: 650)
    corrected_catalog = (repaired, future)
    assert compare(400, ON, predicted(), corrected_catalog).basis == 650
    assert compare(400, ON, predicted(), corrected_catalog).method_version == initial.id
    assert compare(400, date(2027, 1, 1), predicted(), corrected_catalog).basis == 700


def test_correcting_a_historical_height_can_disable_and_restore_only_predicted_comparison() -> None:
    settings = predicted(height=History(175, (Change(date(2026, 1, 1), 159),)))
    assert compare(400, date(2025, 12, 31), settings).unavailable is None
    assert compare(400, ON, settings).unavailable == "height_outside_method"
    repaired = replace(settings, height=History(175, (Change(date(2026, 1, 1), 180),)))
    assert compare(400, ON, repaired).unavailable is None


def test_direct_method_does_not_extrapolate_outside_supported_parameters() -> None:
    cases: tuple[tuple[Sex, int, int], ...] = (
        ("male", 17, 175),
        ("female", 86, 160),
        ("male", 40, 191),
        ("female", 40, 151),
    )
    for sex, age, height in cases:
        with pytest.raises(ValueError, match="method_parameters_unsupported"):
            nunn_gregg_eu(sex, age, height)


def test_leap_birthday_changes_applicability_on_first_of_march() -> None:
    settings = predicted(birth_date=date(2008, 2, 29))
    assert compare(400, date(2026, 2, 28), settings).unavailable == "age_outside_method"
    assert compare(400, date(2026, 3, 1), settings).unavailable is None


def test_bad_method_catalog_is_not_used_for_medical_results() -> None:
    initial = METHODS[0]
    for catalog in ((), (initial, initial), (replace(initial, effective_on=ON), initial)):
        with pytest.raises(ValueError, match="method_catalog_invalid"):
            method_on(ON, catalog)
    with pytest.raises(ValueError, match="method_date_unsupported"):
        method_on(date(2009, 12, 31))


@pytest.mark.parametrize("bad_basis", [float("nan"), float("inf"), 0.0, -1.0])
def test_nonfinite_or_nonpositive_output_is_not_a_medical_result(bad_basis: float) -> None:
    bad = replace(METHODS[0], calculate=lambda _s, _a, _h: bad_basis)
    with pytest.raises(ValueError, match="method_result_invalid"):
        compare(400, ON, predicted(), (bad,))
