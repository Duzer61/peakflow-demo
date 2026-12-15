"""Сравнение исходной ПСВ с действующей на её DATE основой."""

from dataclasses import asdict, dataclass, replace
from datetime import date
from fractions import Fraction
from hashlib import sha256
from json import dumps
from math import isfinite

from peakflow.measurements.limits import PEF_MAX

from .calendar import full_years
from .formatting import half_up
from .methods import METHODS, Method, calculation_version, method_on
from .models import Comparison, History, Mode, Settings, Sex, Zone, positive_integer

# Единый источник точных границ для исходных измерений и фоновых полос.
RED_PERCENT = 50
GREEN_PERCENT = 80


def basis_on(on: date, settings: Settings, methods: tuple[Method, ...] = METHODS) -> Comparison:
    """Выбрать основу на DATE без измерения; неполноту вернуть как unavailable."""
    mode = settings.mode.at(on)
    if mode is None:
        return Comparison(mode=None, unavailable="not_configured")
    method_id: str | None = None
    if mode == "personal":
        personal = settings.personal.at(on)
        if personal is None:
            return Comparison(mode=mode, unavailable="parameters_missing")
        basis = float(personal)
    else:
        method = method_on(on, methods)
        method_id = method.id
        height = settings.height.at(on)
        if settings.birth_date is None or settings.sex is None or height is None:
            return Comparison(mode=mode, method_version=method_id, unavailable="parameters_missing")
        age = -1 if settings.birth_date > on else full_years(settings.birth_date, on)
        if not method.age_range[0] <= age <= method.age_range[1]:
            return Comparison(mode=mode, method_version=method_id, unavailable="age_outside_method")
        limits = method.male_height if settings.sex == "male" else method.female_height
        if not limits[0] <= height <= limits[1]:
            return Comparison(
                mode=mode, method_version=method_id, unavailable="height_outside_method"
            )
        basis = method.calculate(settings.sex, age, height)
    if not isfinite(basis) or basis <= 0:
        raise ValueError("method_result_invalid")
    return Comparison(
        mode=mode,
        basis=basis,
        basis_display=("≈" if mode == "predicted" else "") + str(half_up(Fraction(basis))),
        method_version=method_id,
    )


def zone_boundaries(basis: float) -> tuple[Fraction, Fraction]:
    """Вернуть точные пороги в л/мин, до округления для SVG или display."""
    return Fraction(basis) * RED_PERCENT / 100, Fraction(basis) * GREEN_PERCENT / 100


@dataclass(frozen=True, repr=False)
class ActiveBasis:
    """Вычисленная на местную дату основа, точные пороги и идентичность чтения."""

    value: Comparison
    thresholds: tuple[Fraction, Fraction] | None
    identity: str
    version: str
    method: Method | None


def active_basis(
    on: date,
    mode: Mode | None,
    birth_date: date | None,
    sex: Sex | None,
    height: int | None,
    personal: int | None,
) -> ActiveBasis:
    """Один раз выбрать метод и пороги для всего диапазона из действующих входов."""
    settings = Settings(birth_date, sex, History(height), History(personal), History(mode))
    value = basis_on(on, settings) if mode else Comparison(mode=None)
    version = calculation_version(on, on)
    # Возраст идентифицирует смену входа метода даже при равных отображаемых числах.
    age = (
        full_years(birth_date, on)
        if mode == "predicted" and birth_date and birth_date <= on
        else None
    )
    payload = dumps([version, age, asdict(value)], sort_keys=True, allow_nan=False)
    return ActiveBasis(
        value,
        zone_boundaries(value.basis) if value.basis is not None else None,
        sha256(payload.encode()).hexdigest(),
        version,
        method_on(on) if value.method_version and value.basis is not None else None,
    )


def compare_active(pef: int, basis: ActiveBasis) -> Comparison:
    """Применить готовые пороги к исходному измерению до округления процента."""
    return compare_basis(pef, basis.value, basis.thresholds)


def compare(
    pef: int, on: date, settings: Settings, methods: tuple[Method, ...] = METHODS
) -> Comparison:
    """Рассчитать сравнение по старым историям для совместимых расчётных наборов."""
    result = basis_on(on, settings, methods)
    bounds = zone_boundaries(result.basis) if result.basis is not None else None
    return compare_basis(pef, result, bounds)


def compare_basis(
    pef: int, result: Comparison, bounds: tuple[Fraction, Fraction] | None
) -> Comparison:
    """Сохранить одну точную арифметику классификации для обоих форматов."""
    positive_integer(pef, PEF_MAX)
    if result.basis is None or bounds is None:
        return result
    # Fraction сохраняет точное отношение к числу, вычисленному методом;
    # личные целые основы дают полностью рациональный процент.
    percent = Fraction(pef * 100) / Fraction(result.basis)
    red_upper, green_lower = bounds
    zone: Zone = "red" if pef < red_upper else "yellow" if pef < green_lower else "green"
    rounded = half_up(percent)
    display = f"{rounded}%"
    if percent < RED_PERCENT and rounded == RED_PERCENT:
        display = f"<{RED_PERCENT}%"
    elif percent < GREEN_PERCENT and rounded == GREEN_PERCENT:
        display = f"<{GREEN_PERCENT}%"
    return replace(result, percent=float(percent), percent_display=display, zone=zone)
