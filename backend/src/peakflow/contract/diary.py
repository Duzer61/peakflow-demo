"""
DTO дневника и действующей настройки сравнения.

Runtime проверяет владельца, ревизии и серверное местное сегодня.
Дополнительные поля сохраняют полный серверный расчёт без повторения в браузере.
"""

from datetime import date
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from peakflow.accounts.limits import BIRTH_MIN_DATE
from peakflow.calculations.models import DetailPreference, Sex, Unavailable
from peakflow.measurements.limits import (
    COMMENT_MAX,
    HISTORY_DAYS,
)

from .common import (
    DTO,
    DateRange,
    Day,
    Detail,
    LocalDate,
    Mode,
    Mutation,
    Pef,
    Period,
    Revision,
    Token,
    Zone,
)


class Symptoms(DTO):
    """False означает отсутствие отметки, а не медицинское отрицание симптома."""

    cough: bool = False
    breathlessness: bool = False
    wheezing: bool = False
    chest_tightness: bool = False


class MeasurementInput(DTO):
    """Полные пользовательские поля записи; перенос — обычное изменение."""

    date: Day
    period: Period
    pef: Pef
    symptoms: Symptoms
    comment: Annotated[str, Field(max_length=COMMENT_MAX)]
    timezone: str

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value: str) -> str:
        """Использовать общую проверку зоны диапазона и записи."""
        return DateRange.known_timezone(value)


class Measurement(DTO):
    """Исходная запись без токенов и скрытых владельцев."""

    id: UUID
    revision: Revision
    date: Day
    period: Period
    pef: Pef
    symptoms: Symptoms
    comment: Annotated[str, Field(max_length=COMMENT_MAX)]


class MeasurementCreate(Mutation):
    """Создание и RAM-восстановление используют один контракт с новым ID."""

    measurement: MeasurementInput
    undo_deletion_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)


class MeasurementUpdate(Mutation):
    """Редактирование проверяет ревизию открытой формы."""

    measurement: MeasurementInput
    expected_revision: Revision


class ReadContext(DTO):
    """Контекст одного снимка; владелец скрыт внутри защищённого cursor."""

    range: DateRange
    measurements_revision: Revision
    comparison_revision: Revision
    calculation_version: str
    basis_id: str


class ComparisonValue(DTO):
    """Частичный расчёт явно объясняет отсутствие базы/процента/зоны."""

    mode: Mode | None = None
    basis_display: str | None = None
    basis: float | None
    percent: float | None
    percent_display: str | None
    zone: Zone | None
    unavailable: Unavailable | None
    method_version: str | None


class HistoryEntry(DTO):
    """Полные поля для формы и RAM-отмены вместе с серверным сравнением."""

    measurement: Measurement
    comparison: ComparisonValue
    basis_id: str


class HistoryDay(DTO):
    """День передаётся целиком, максимум по одной записи каждого периода."""

    date: Day
    am: HistoryEntry | None
    pm: HistoryEntry | None


class HistoryPage(DTO):
    """Непрозрачный cursor содержит последнюю полную дату и весь read-context."""

    context: ReadContext
    days: Annotated[list[HistoryDay], Field(max_length=HISTORY_DAYS)]
    next_cursor: Token | None


class OverviewRequest(DateRange):
    """Первый согласованный обзор и фактическая детализация."""

    detail: DetailPreference


class MeanValue(DTO):
    """Точное серверное среднее и отдельная отображаемая величина."""

    value: float | None
    display: int | None


class CoverageValue(DTO):
    """Заполненность и точный допуск до отображаемого округления."""

    count: int
    expected: int
    percent: float
    display: str
    sufficient: bool


class SampleValue(DTO):
    """Исходная AM/PM-часть компактной точки без комментария."""

    pef: Pef
    comparison: ComparisonValue


class ShareValue(DTO):
    """Доля существующих записей, пропуски в знаменатель не входят."""

    zone: Zone | None
    count: int
    fraction: float
    display: str


class ChartPoint(DTO):
    """Компактная проекция; длинные комментарии не включаются."""

    mean: MeanValue | None = None
    coverage: CoverageValue | None = None
    am: SampleValue | None = None
    pm: SampleValue | None = None
    shares: list[ShareValue] = Field(default_factory=list)
    start: Day
    end: Day
    period: Period | None
    pef: float | None
    count: int
    comparison: ComparisonValue
    red_count: int
    yellow_count: int
    green_count: int
    without_comparison_count: int


class Statistics(DTO):
    """Статистика всего диапазона с явными пустыми значениями."""

    coverage: CoverageValue | None = None
    average: MeanValue | None = None
    am_mean: MeanValue | None = None
    pm_mean: MeanValue | None = None
    measurement_count: int
    expected_slots: int
    complete_days: int
    average_pef: float | None
    maximum_pef: Pef | None
    coverage_percent: int
    average_am: float | None
    average_pm: float | None
    red_count: int
    yellow_count: int
    green_count: int
    without_comparison_count: int


class ZoneBand(DTO):
    """Фон на включённом интервале DATE, готовые пороги в л/мин или причина отсутствия."""

    start: Day
    end: Day
    red_upper: float | None
    green_lower: float | None
    unavailable: Unavailable | None


class Overview(DTO):
    """График, статистика и первая история одного согласованного чтения."""

    local: LocalDate
    context: ReadContext
    detail: Detail
    points: list[ChartPoint]
    has_earlier_measurements: bool
    comparison: ComparisonValue
    zone_bands: list[ZoneBand]
    statistics: Statistics
    history: HistoryPage


class HistoryRequest(DTO):
    """Cursor не является авторизацией и не передаётся query-строкой."""

    cursor: Token


class ComparisonSettings(DTO):
    """Текущие входы пользователя без закрытой истории и данных для подстановки."""

    birth_date: Annotated[date, Field(ge=BIRTH_MIN_DATE)] | None
    sex: Sex | None
    height: Annotated[int, Field(strict=True, gt=0)] | None
    personal_pef: Pef | None
    mode: Literal["none", "personal", "predicted"]

    @model_validator(mode="after")
    def active_personal_value(self) -> Self:
        """Подстановка прежнего личного значения требует явного выбора."""
        if self.mode != "personal" and self.personal_pef is not None:
            raise ValueError("inactive_personal_pef")
        return self


class ComparisonState(DTO):
    """Действующая настройка, расчёт и единственное доступное прошлое значение."""

    revision: Revision
    settings: ComparisonSettings
    comparison: ComparisonValue
    last_personal_pef: Pef | None


class ComparisonPreviewRequest(DTO):
    """Вариант для подтверждения связан с ревизией и IANA-зоной дневника."""

    expected_revision: Revision
    settings: ComparisonSettings
    timezone: str

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value: str) -> str:
        """Применить общую проверку календарной зоны."""
        return DateRange.known_timezone(value)


class ComparisonPreview(DTO):
    """Обе фактические основы и MAC показанного варианта."""

    expected_revision: Revision
    confirmation: Token
    previous: ComparisonValue
    proposed: ComparisonValue


class ComparisonApply(Mutation, ComparisonPreviewRequest):
    """Применение заново проверяет права, ревизию и показанный payload."""

    confirmation: Token


class Today(DTO):
    """Сводка сегодняшнего дня отделена от выбранного диапазона."""

    local: LocalDate
    basis_id: str
    am: HistoryEntry | None
    pm: HistoryEntry | None


class TodayRequest(DTO):
    """IANA-зона без привязки к диапазону графика."""

    timezone: str

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value: str) -> str:
        """Использовать общую проверку зоны."""
        return DateRange.known_timezone(value)
