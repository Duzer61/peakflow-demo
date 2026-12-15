"""Расчёт диапазона без обращения к БД, HTTP, часам или файловой системе."""

from collections.abc import Sequence
from datetime import date, timedelta
from fractions import Fraction

from .calendar import resolve_detail, validate_range
from .comparison import ActiveBasis, compare, compare_active
from .formatting import COVERAGE_MIN_PERCENT, coverage_display, half_up, share_display
from .methods import METHODS, Method, calculation_version, method_on
from .models import (
    PERIODS,
    PERIODS_PER_DAY,
    Detail,
    DetailPreference,
    Entry,
    Measurement,
    Period,
    Settings,
    Zone,
)
from .results import (
    CalculationSet,
    Coverage,
    Mean,
    MethodInfo,
    Point,
    Sample,
    Share,
    Statistics,
    ZoneCounts,
)

# Исторические наборы сравнения сохраняют прежнюю границу автодетализации.
LEGACY_PERIODS_MAX_DAYS = 7
LEGACY_MONTHS_MIN_DAYS = 91


def _mean(entries: Sequence[Entry], allowed: bool = True) -> Mean:
    """Считать по исходным ПСВ; отсутствие допуска или записей даёт null, не ноль."""
    if not entries or not allowed:
        return Mean(None, None)
    # Усреднение агрегатов исказило бы вес дней с разным числом записей.
    value = Fraction(sum(entry.measurement.pef for entry in entries), len(entries))
    return Mean(float(value), half_up(value))


def _coverage(count: int, expected: int) -> Coverage:
    """Получить точную достаточность при положительном числе ожидаемых слотов."""
    # Решение о 50% принимается до float/display, без ошибки округлённого процента.
    return Coverage(
        count,
        expected,
        float(Fraction(count * 100, expected)),
        coverage_display(count, expected),
        count * 100 >= expected * COVERAGE_MIN_PERCENT,
    )


def _counts(entries: Sequence[Entry]) -> ZoneCounts:
    zones = [entry.comparison.zone for entry in entries]
    return ZoneCounts(
        zones.count("red"), zones.count("yellow"), zones.count("green"), zones.count(None)
    )


def _sample(entry: Entry | None) -> Sample | None:
    """Отличить пропуск слота от записи, у которой сравнение unavailable."""
    return None if entry is None else Sample(entry.measurement.pef, entry.comparison)


def _point(
    start: date, end: date, entries: Sequence[Entry], detail: Detail, period: Period | None = None
) -> Point:
    """Собрать точку периода/дня/месяца; порог среднего нужен только месяцу."""
    expected = 1 if period is not None else ((end - start).days + 1) * PERIODS_PER_DAY
    coverage = _coverage(len(entries), expected)
    counts = _counts(entries)
    am = next((entry for entry in entries if entry.measurement.period == "am"), None)
    pm = next((entry for entry in entries if entry.measurement.period == "pm"), None)
    shares: tuple[Share, ...] = ()
    if detail == "months":
        am = pm = None
        if entries:
            categories: tuple[tuple[Zone | None, int], ...] = (
                ("red", counts.red),
                ("yellow", counts.yellow),
                ("green", counts.green),
                (None, counts.without_comparison),
            )
            # Знаменатель — имеющиеся записи, включая unavailable, без пропусков слотов.
            shares = tuple(
                Share(
                    zone,
                    count,
                    float(Fraction(count, len(entries))),
                    share_display(count, len(entries)),
                )
                for zone, count in categories
            )
    return Point(
        start,
        end,
        period,
        _mean(entries, detail != "months" or coverage.sufficient),
        coverage,
        counts,
        _sample(am),
        _sample(pm),
        shares,
    )


def _points(
    entries: tuple[Entry, ...], start: date, end: date, detail: Detail
) -> tuple[Point, ...]:
    """Построить также пустые слоты; месяцы пересекаются только с выбранным диапазоном."""
    days: dict[date, list[Entry]] = {}
    months: dict[tuple[int, int], list[Entry]] = {}
    for entry in entries:
        day = entry.measurement.date
        days.setdefault(day, []).append(entry)
        months.setdefault((day.year, day.month), []).append(entry)
    points: list[Point] = []
    cursor = start
    while cursor <= end:
        if detail == "months":
            next_month = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
            last = min(end, next_month - timedelta(days=1))
            points.append(_point(cursor, last, months.get((cursor.year, cursor.month), []), detail))
            cursor = last + timedelta(days=1)
        else:
            day_entries = days.get(cursor, [])
            if detail == "periods":
                for period in PERIODS:
                    points.append(
                        _point(
                            cursor,
                            cursor,
                            [entry for entry in day_entries if entry.measurement.period == period],
                            detail,
                            period,
                        )
                    )
            else:
                points.append(_point(cursor, cursor, day_entries, detail))
            cursor += timedelta(days=1)
    return tuple(points)


def _statistics(entries: tuple[Entry, ...], start: date, end: date) -> Statistics:
    """Свести исходники всего диапазона, с общим допуском для средних AM/PM."""
    coverage = _coverage(len(entries), ((end - start).days + 1) * PERIODS_PER_DAY)
    per_day: dict[date, int] = {}
    for entry in entries:
        day = entry.measurement.date
        per_day[day] = per_day.get(day, 0) + 1
    return Statistics(
        coverage=coverage,
        complete_days=sum(count == PERIODS_PER_DAY for count in per_day.values()),
        average=_mean(entries, coverage.sufficient),
        maximum=max((entry.measurement.pef for entry in entries), default=None),
        average_am=_mean([e for e in entries if e.measurement.period == "am"], coverage.sufficient),
        average_pm=_mean([e for e in entries if e.measurement.period == "pm"], coverage.sufficient),
        counts=_counts(entries),
    )


def calculate(
    measurements: Sequence[Measurement],
    settings: Settings | ActiveBasis,
    start: date,
    end: date,
    today: date,
    detail: DetailPreference = "auto",
    methods: tuple[Method, ...] = METHODS,
) -> CalculationSet:
    """
    Подготовить полные записи, компактные точки и статистику одного диапазона.

    today задаётся явно; функция не читает часы/БД и не меняет входы. Требует
    записи только внутри диапазона, уникальные ID и слоты, иначе ValueError.
    Порядок результата DATE ASC, AM перед PM. Display вычисляется с точной
    арифметикой до преобразования numeric values в float; содержимое записей
    не сокращается при выборе детализации графика.
    """
    validate_range(start, end, today)
    days = (end - start).days + 1
    resolved: Detail
    if isinstance(settings, ActiveBasis):
        resolved = resolve_detail(days, detail)
    elif detail == "auto":
        if days <= LEGACY_PERIODS_MAX_DAYS:
            resolved = "periods"
        elif days < LEGACY_MONTHS_MIN_DAYS:
            resolved = "days"
        else:
            resolved = "months"
    elif detail in ("periods", "days", "months"):
        resolved = detail
    else:
        raise ValueError("detail_invalid")
    slots: set[tuple[date, Period]] = set()
    ids = set()
    for measurement in measurements:
        if not start <= measurement.date <= end:
            raise ValueError("measurement_outside_range")
        slot = (measurement.date, measurement.period)
        if slot in slots:
            raise ValueError("measurement_slot_duplicate")
        if measurement.id in ids:
            raise ValueError("measurement_id_duplicate")
        slots.add(slot)
        ids.add(measurement.id)
    entries = tuple(
        Entry(
            measurement,
            compare_active(measurement.pef, settings)
            if isinstance(settings, ActiveBasis)
            else compare(measurement.pef, measurement.date, settings, methods),
        )
        for measurement in sorted(measurements, key=lambda row: (row.date, row.period))
    )
    applicable: tuple[Method, ...]
    if isinstance(settings, ActiveBasis):
        version = settings.version
        applicable = (settings.method,) if settings.method else ()
    else:
        version = calculation_version(start, end, methods)
        applicable = (method_on(start, methods),) + tuple(
            method for method in methods if start < method.effective_on <= end
        )
    return CalculationSet(
        start=start,
        end=end,
        today=today,
        detail=resolved,
        calculation_version=version,
        methods=tuple(
            MethodInfo(m.id, m.effective_on, m.implementation_revision, m.sources)
            for m in applicable
        ),
        entries=entries,
        points=_points(entries, start, end, resolved),
        statistics=_statistics(entries, start, end),
    )
