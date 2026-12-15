"""Неизменяемые входы и результаты чистого расчётного ядра."""

from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date
from typing import Literal
from uuid import UUID

from peakflow.accounts.limits import BIRTH_MIN_DATE
from peakflow.measurements.limits import COMMENT_MAX, MEASUREMENT_MIN_DATE, PEF_MAX, PEF_MIN

# JSON-число хранится точно при 53 значащих двоичных разрядах.
MAX_REVISION = 2**53 - 1

Mode = Literal["personal", "predicted"]
Sex = Literal["male", "female"]
Period = Literal["am", "pm"]
Zone = Literal["red", "yellow", "green"]
Detail = Literal["periods", "days", "months"]
DetailPreference = Literal["auto", "periods", "days", "months"]
# Порядок задаёт вывод исходных измерений и количество ожидаемых слотов на день.
PERIODS: tuple[Period, ...] = ("am", "pm")
PERIODS_PER_DAY = len(PERIODS)
Unavailable = Literal[
    "not_configured", "parameters_missing", "age_outside_method", "height_outside_method"
]


def positive_integer(value: int, maximum: int | None = None) -> None:
    """Не принимать bool/дробь и не исправлять вход молчаливым округлением."""
    if type(value) is not int or value < PEF_MIN or (maximum is not None and value > maximum):
        raise ValueError("integer_outside_limits")


@dataclass(frozen=True, repr=False)
class Change[T]:
    """Переход действует с даты включительно."""

    date: date
    value: T


@dataclass(frozen=True, repr=False)
class History[T]:
    """
    Неизменяемая база и датированные переходы одного параметра.

    Конструктор сортирует tuple переходов, отвергает дубли дат и переходы
    без базы; предметные пределы значений проверяет Settings. Поиск at
    включает переход на указанную дату, не переносит позднее значение назад.
    """

    base: T | None = None
    changes: tuple[Change[T], ...] = ()

    def __post_init__(self) -> None:
        """Проверить структуру и канонизировать порядок переходов."""
        if not isinstance(self.changes, tuple):
            raise ValueError("history_not_immutable")
        if self.changes and self.base is None:
            raise ValueError("history_base_missing")
        dates = [change.date for change in self.changes]
        if len(dates) != len(set(dates)):
            raise ValueError("history_date_duplicate")
        if any(day < MEASUREMENT_MIN_DATE for day in dates):
            raise ValueError("history_date_invalid")
        object.__setattr__(self, "changes", tuple(sorted(self.changes, key=lambda row: row.date)))

    def at(self, on: date) -> T | None:
        """Выбрать последнее действие без переноса поздней настройки назад."""
        index = bisect_right(self.changes, on, key=lambda change: change.date)
        return self.base if index == 0 else self.changes[index - 1].value

    def values(self) -> tuple[T, ...]:
        """Вернуть только заданные значения для предметной проверки."""
        return (() if self.base is None else (self.base,)) + tuple(c.value for c in self.changes)


@dataclass(frozen=True, repr=False)
class Settings:
    """Общие параметры и три независимые истории; отсутствие сравнения законно."""

    birth_date: date | None = None
    sex: Sex | None = None
    height: History[int] = field(default_factory=History)
    personal: History[int] = field(default_factory=History)
    mode: History[Mode] = field(default_factory=History)

    def __post_init__(self) -> None:
        """Проверить вход без запрета неполных или неприменимых параметров."""
        if self.birth_date is not None and self.birth_date < BIRTH_MIN_DATE:
            raise ValueError("birth_date_invalid")
        if self.sex not in (None, "male", "female"):
            raise ValueError("sex_invalid")
        for height in self.height.values():
            positive_integer(height)
        for pef in self.personal.values():
            positive_integer(pef, PEF_MAX)
        if any(mode not in ("personal", "predicted") for mode in self.mode.values()):
            raise ValueError("mode_invalid")


@dataclass(frozen=True, repr=False)
class Symptoms:
    """Отсутствие отметки не означает медицинское отсутствие симптома."""

    cough: bool = False
    breathlessness: bool = False
    wheezing: bool = False
    chest_tightness: bool = False


@dataclass(frozen=True, repr=False)
class Measurement:
    """Полная исходная запись; не используется в компактных точках графика."""

    id: UUID
    date: date
    period: Period
    pef: int
    symptoms: Symptoms = field(default_factory=Symptoms)
    comment: str = ""
    revision: int = 1

    def __post_init__(self) -> None:
        """Отклонить нарушенные статические пределы без отражения содержимого."""
        positive_integer(self.pef, PEF_MAX)
        positive_integer(self.revision, MAX_REVISION)
        if self.period not in ("am", "pm") or self.date < MEASUREMENT_MIN_DATE:
            raise ValueError("measurement_invalid")
        if len(self.comment) > COMMENT_MAX:
            raise ValueError("comment_too_long")


@dataclass(frozen=True, repr=False)
class Comparison:
    """Среднее не получает зону; эта модель относится к исходному измерению."""

    mode: Mode | None
    basis: float | None = None
    basis_display: str | None = None
    percent: float | None = None
    percent_display: str | None = None
    zone: Zone | None = None
    unavailable: Unavailable | None = None
    method_version: str | None = None


@dataclass(frozen=True, repr=False)
class Entry:
    """Полная запись и её сравнение, без изменения исходного объекта."""

    measurement: Measurement
    comparison: Comparison
