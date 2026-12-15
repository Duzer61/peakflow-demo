"""Кусочно-постоянный фон графика из тех же правил, что и сравнение записей."""

from dataclasses import dataclass, replace
from datetime import date, timedelta

from .calendar import validate_range
from .comparison import ActiveBasis, basis_on, zone_boundaries
from .methods import METHODS, Method
from .models import Settings, Unavailable


@dataclass(frozen=True, repr=False)
class ZoneBand:
    """Включённые DATE-границы; NULL-пороги означают нейтральный фон."""

    start: date
    end: date
    red_upper: float | None
    green_lower: float | None
    unavailable: Unavailable | None


def zone_bands(
    start: date, end: date, today: date, settings: Settings, methods: tuple[Method, ...] = METHODS
) -> tuple[ZoneBand, ...]:
    """
    Построить фон для каждой даты, включая пустые, и объединить равные соседние.

    Вызывается после закрытия RR-снимка. Предел диапазона ограничивает проход
    1827 днями. Суточный выбор учитывает день рождения и версии без отдельной
    копии календарных/медицинских правил; текущую основу назад не переносим.
    """
    validate_range(start, end, today)
    result: list[ZoneBand] = []
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        comparison = basis_on(day, settings, methods)
        bounds = zone_boundaries(comparison.basis) if comparison.basis is not None else None
        band = ZoneBand(
            day,
            day,
            float(bounds[0]) if bounds else None,
            float(bounds[1]) if bounds else None,
            comparison.unavailable,
        )
        if result and replace(result[-1], start=day, end=day) == band:
            result[-1] = replace(result[-1], end=day)
        else:
            result.append(band)
    return tuple(result)


def active_zone_band(start: date, end: date, basis: ActiveBasis) -> ZoneBand:
    """Применить общий фон к полному диапазону, включая пустые календарные слоты."""
    bounds = basis.thresholds
    return ZoneBand(
        start,
        end,
        float(bounds[0]) if bounds else None,
        float(bounds[1]) if bounds else None,
        basis.value.unavailable,
    )
