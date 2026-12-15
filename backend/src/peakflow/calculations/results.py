"""Типизированные проекции для будущего HTTP-адаптера и модели PDF."""

from dataclasses import dataclass
from datetime import date

from .models import Comparison, Detail, Entry, Period, Zone


@dataclass(frozen=True, repr=False)
class Mean:
    """Полное вычисленное значение и отдельное отображение half-up."""

    value: float | None
    display: int | None


@dataclass(frozen=True, repr=False)
class Coverage:
    """Точные количества определяют доступность, подпись не меняет порог."""

    count: int
    expected: int
    percent: float
    display: str
    sufficient: bool


@dataclass(frozen=True, repr=False)
class ZoneCounts:
    """Существующие записи без сравнения отделены от пропусков."""

    red: int
    yellow: int
    green: int
    without_comparison: int


@dataclass(frozen=True, repr=False)
class Share:
    """Доля от исходных записей; независимые подписи могут не давать 100%."""

    zone: Zone | None
    count: int
    fraction: float
    display: str


@dataclass(frozen=True, repr=False)
class Sample:
    """Компактная часть AM/PM без ID, симптомов и длинного комментария."""

    pef: int
    comparison: Comparison


@dataclass(frozen=True, repr=False)
class Point:
    """Нет общей зоны среднего; дневные части сохраняют исходные сравнения."""

    start: date
    end: date
    period: Period | None
    mean: Mean
    coverage: Coverage
    counts: ZoneCounts
    am: Sample | None
    pm: Sample | None
    shares: tuple[Share, ...]


@dataclass(frozen=True, repr=False)
class Statistics:
    """Сводка всего диапазона; периодные средние имеют тот же общий допуск."""

    coverage: Coverage
    complete_days: int
    average: Mean
    maximum: int | None
    average_am: Mean
    average_pm: Mean
    counts: ZoneCounts


@dataclass(frozen=True)
class MethodInfo:
    """Происхождение результатов, без исполняемого callable в модели данных."""

    id: str
    effective_on: date
    implementation_revision: str
    sources: tuple[str, ...]


@dataclass(frozen=True, repr=False)
class CalculationSet:
    """Полный результат; entries хранят исходники, points — компактную проекцию."""

    start: date
    end: date
    today: date
    detail: Detail
    calculation_version: str
    methods: tuple[MethodInfo, ...]
    entries: tuple[Entry, ...]
    points: tuple[Point, ...]
    statistics: Statistics
