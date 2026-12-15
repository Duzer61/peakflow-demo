"""Неизменный контракт renderer, не связанный с SQL или HTTP."""

from dataclasses import replace
from datetime import datetime
from typing import Literal, Self, get_args

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from peakflow.calculations.comparison import ActiveBasis
from peakflow.calculations.models import Comparison, Settings
from peakflow.calculations.results import CalculationSet
from peakflow.calculations.zones import ZoneBand
from peakflow.contract.common import DTO, DateRange, Revision
from peakflow.contract.diary import ReadContext
from peakflow.contract.reports import ReportParameters as ReportParameters
from peakflow.measurements.comments import normalize_comment
from peakflow.reports.limits import REPORT_COMMENT_CODEPOINTS_MAX


class CommentsLimitExceeded(ValueError):
    """Безопасный отказ с числами для предупреждения, без текста комментариев."""

    def __init__(self, total: int) -> None:
        """Сохранить фактическую сумму и действующий предел, не отражая исходники."""
        super().__init__("report_comments_limit")
        self.total = total
        self.limit = REPORT_COMMENT_CODEPOINTS_MAX


class FixedRange(DateRange):
    """Неизменные даты/зона сохранённого отчёта, без изменения экранного DTO."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class FixedParameters(ReportParameters):
    """Глубоко неизменная копия параметров запроса для renderer."""

    range: FixedRange

    @field_validator("range", mode="before")
    @classmethod
    def freeze_range(cls, value: object) -> object:
        """Копировать обычный DTO, чтобы renderer не зависел от чужой мутации."""
        return value.model_dump() if isinstance(value, DateRange) else value


class FixedContext(DTO):
    """Зафиксированные ревизии и диапазон того же RR."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)
    range: FixedRange
    measurements_revision: Revision
    comparison_revision: Revision
    calculation_version: str
    basis_id: str | None = None

    @field_validator("range", mode="before")
    @classmethod
    def freeze_range(cls, value: object) -> object:
        """Копировать обычный DTO, чтобы renderer не зависел от чужой мутации."""
        return value.model_dump() if isinstance(value, DateRange) else value


# Числа входят в сохранённую модель. V1 содержит истории, V2 — действующую основу.
ReportFormatVersion = Literal[1, 2]
SUPPORTED_REPORT_FORMATS: tuple[ReportFormatVersion, ...] = get_args(ReportFormatVersion)
LEGACY_HISTORY_FORMAT, ACTIVE_BASIS_FORMAT = SUPPORTED_REPORT_FORMATS


class ReportModel(BaseModel):
    """Владеть всеми исходниками и готовыми числами; repr не раскрывает дневник."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)
    format_version: ReportFormatVersion = LEGACY_HISTORY_FORMAT
    parameters: FixedParameters = Field(repr=False)
    prepared_at: AwareDatetime
    context: FixedContext = Field(repr=False)
    settings: Settings | None = Field(default=None, repr=False)
    comparison: Comparison | None = Field(default=None, repr=False)
    calculated: CalculationSet = Field(repr=False)
    bands: tuple[ZoneBand, ...] = Field(repr=False)

    @model_validator(mode="after")
    def versioned_comparison(self) -> Self:
        """Старые снимки сохраняют истории; новые содержат только применённую основу."""
        if self.format_version == LEGACY_HISTORY_FORMAT:
            if self.settings is None or self.comparison is not None:
                raise ValueError("report_format_unsupported")
        elif self.settings is not None or self.comparison is None or not self.context.basis_id:
            raise ValueError("report_format_unsupported")
        return self

    @model_validator(mode="after")
    def comments_policy(self) -> Self:
        """
        Не принимать запрещённый объём даже при восстановлении snapshot JSON.

        Числа/группировка уже рассчитаны до этой проверки и не меняются.
        Выключенные комментарии должны отсутствовать в сохранённом наборе,
        а не просто скрываться в вёрстке с сохранением медицинского текста в БД.
        """
        if not self.parameters.include_comments and any(
            entry.measurement.comment for entry in self.calculated.entries
        ):
            raise ValueError("report_comments_disabled_content")
        if self.parameters.include_comments:
            # Старый snapshot может содержать лишние пустые строки. Меняется
            # только текстовая проекция, без перечитывания дневника/медицинских чисел.
            object.__setattr__(self, "calculated", comment_projection(self.calculated, True))
        total = sum(len(entry.measurement.comment) for entry in self.calculated.entries)
        if self.parameters.include_comments and total > REPORT_COMMENT_CODEPOINTS_MAX:
            raise CommentsLimitExceeded(total)
        return self


def comment_projection(calculated: CalculationSet, include: bool) -> CalculationSet:
    """Скопировать только изменяемые тексты; расчёты и исходный набор не мутировать."""
    entries = []
    changed = False
    for entry in calculated.entries:
        comment = normalize_comment(entry.measurement.comment) if include else ""
        if comment != entry.measurement.comment:
            changed = True
            entry = replace(entry, measurement=replace(entry.measurement, comment=comment))
        entries.append(entry)
    return replace(calculated, entries=tuple(entries)) if changed else calculated


def prepare(
    parameters: ReportParameters,
    prepared_at: datetime,
    context: ReadContext | FixedContext,
    settings: Settings | ActiveBasis,
    calculated: CalculationSet,
    bands: tuple[ZoneBand, ...],
) -> ReportModel:
    """Собрать модель после закрытия чтения RR; не сохранять и не пересчитывать."""
    if not calculated.entries:
        raise ValueError("report_empty")
    if (
        parameters.range.start != calculated.start
        or parameters.range.end != calculated.end
        or parameters.detail != calculated.detail
        or context.range.model_dump() != parameters.range.model_dump()
        or context.calculation_version != calculated.calculation_version
    ):
        raise ValueError("report_context_mismatch")
    # Для PDF сначала нормализуем текст, затем считаем действительно выводимые
    # кодовые точки. Исторические записи дневника не перезаписываются.
    calculated = comment_projection(calculated, parameters.include_comments)
    if parameters.include_comments:
        total = sum(len(entry.measurement.comment) for entry in calculated.entries)
        if total > REPORT_COMMENT_CODEPOINTS_MAX:
            raise CommentsLimitExceeded(total)
    return ReportModel(
        parameters=FixedParameters.model_validate(parameters.model_dump()),
        prepared_at=prepared_at,
        context=FixedContext.model_validate(context.model_dump()),
        format_version=ACTIVE_BASIS_FORMAT
        if isinstance(settings, ActiveBasis)
        else LEGACY_HISTORY_FORMAT,
        settings=settings if isinstance(settings, Settings) else None,
        comparison=settings.value if isinstance(settings, ActiveBasis) else None,
        calculated=calculated,
        bands=bands,
    )


def segments[T](values: tuple[T, ...], limit: int) -> tuple[tuple[T, ...], ...]:
    """Равномерно разбить группы без усечения и без короткого хвоста."""
    if limit < 1:
        raise ValueError("segment_limit_invalid")
    if not values:
        return ()
    count = (len(values) + limit - 1) // limit
    size, remainder = divmod(len(values), count)
    result = []
    offset = 0
    for index in range(count):
        length = size + (index < remainder)
        result.append(values[offset : offset + length])
        offset += length
    return tuple(result)
