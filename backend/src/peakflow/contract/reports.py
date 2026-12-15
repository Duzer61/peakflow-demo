"""DTO принятия и статуса PDF-отчёта."""

from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, ConfigDict, Field

from peakflow.reports.limits import ReportState

from .common import (
    DTO,
    DateRange,
    Detail,
    Language,
    Mutation,
    Name,
)

ReportAppearance = Literal["lines", "bars"]


class ReportParameters(DTO):
    """Параметры фиксируются при принятии, дневник — при подготовке снимка."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    range: DateRange
    language: Language
    name: Name | None = Field(repr=False)
    detail: Detail
    include_comments: bool = Field(default=True, strict=True)
    appearance: ReportAppearance = "lines"


class ReportRequest(Mutation, ReportParameters):
    """Принять выбранные параметры; комментарии включены по умолчанию."""


class ReportStatus(DTO):
    """Явные состояния задания; отсутствие файла не вызывает скрытый рендер."""

    id: UUID
    state: ReportState
    accepted_at: AwareDatetime
    ready_at: AwareDatetime | None
    ready_utc_offset_seconds: int | None = Field(
        default=None,
        description="Смещение зоны заказа при готовности. Для старого файла null означает UTC.",
    )
    available_until: AwareDatetime | None
    downloaded: bool
    comment_codepoints: int | None = None
    error_code: (
        Literal[
            "report_timeout",
            "report_comments_limit",
            "report_empty",
            "report_render_failed",
            "report_file_lost",
            "report_format_unsupported",
        ]
        | None
    )


class ReportCurrent(ReportStatus):
    """Последняя/активная карточка и все ещё доступные файлы владельца."""

    available: list[ReportStatus]
