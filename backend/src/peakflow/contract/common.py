"""Общие типы и метаданные контрактов."""

from datetime import date
from typing import Annotated, Literal, Self
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    field_validator,
    model_validator,
)

from peakflow.accounts.limits import NAME_MAX, PASSWORD_MAX, PASSWORD_MIN
from peakflow.auth.email import display_email
from peakflow.calculations.calendar import range_end_limit
from peakflow.calculations.models import MAX_REVISION
from peakflow.calculations.models import Detail as CalculationDetail
from peakflow.calculations.models import Mode as CalculationMode
from peakflow.calculations.models import Period as CalculationPeriod
from peakflow.calculations.models import Zone as CalculationZone
from peakflow.measurements.limits import (
    MEASUREMENT_MIN_DATE,
    PEF_MAX,
    PEF_MIN,
)
from peakflow.operations.models import OperationKind

# Именованные схемы остаются частью экспортируемого API.
type Detail = CalculationDetail
type Mode = CalculationMode
type Period = CalculationPeriod
type Zone = CalculationZone

type Revision = Annotated[int, Field(strict=True, ge=0, le=MAX_REVISION)]
type Pef = Annotated[int, Field(strict=True, ge=PEF_MIN, le=PEF_MAX)]
type Name = Annotated[str, Field(max_length=NAME_MAX)]
type Password = Annotated[str, Field(min_length=PASSWORD_MIN, max_length=PASSWORD_MAX)]
type Day = Annotated[date, Field(ge=MEASUREMENT_MIN_DATE)]
type Language = Literal["ru", "en"]
type Token = Annotated[str, Field(min_length=1, max_length=4096)]
# Валидация/хранение/SMTP используют технический адрес; только вывод становится читаемым.
type DisplayEmail = Annotated[str, PlainSerializer(display_email, return_type=str)]


class DTO(BaseModel):
    """Закрытый набор полей; неизвестные поля не игнорируются молча."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class DateRange(DTO):
    """Включённый диапазон без привязки календарных DATE к UTC."""

    start: Day
    end: Day
    timezone: str

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value: str) -> str:
        """Отклонить неизвестную зону без неявной замены."""
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError("timezone_unknown") from error
        return value

    @model_validator(mode="after")
    def calendar_range(self) -> Self:
        """Проверить включённый край пяти календарных лет, включая 29 февраля."""
        try:
            limit = range_end_limit(self.start)
        except ValueError as error:
            raise ValueError("range_invalid") from error
        if self.end < self.start or self.end > limit:
            raise ValueError("range_invalid")
        return self


class OperationPermitRequest(DTO):
    """Клиент указывает тип, цель и аккаунт формы для операций от имени аккаунта."""

    kind: OperationKind
    target_id: UUID | None
    expected_account_id: UUID | None = None


class OperationPermit(DTO):
    """Непрозрачное разрешение с достоверным серверным сроком."""

    operation_id: UUID
    permit: Token
    expires_at: AwareDatetime


class Mutation(DTO):
    """Разрешение передаётся только в JSON, никогда в URL."""

    operation: OperationPermit


class RevisionMutation(Mutation):
    """Удаление/смена профиля с явной ревизией."""

    expected_revision: Revision


class OperationResult(DTO):
    """Минимальное подтверждение не является копией медицинского содержимого."""

    operation_id: UUID
    state: Literal["committed", "not_committed", "unknown"]
    resource_id: UUID | None
    resource_revision: Revision | None
    measurements_revision: Revision | None
    comparison_revision: Revision | None


class LocalDate(DTO):
    """Серверное время и вычисленная местная дата для явного обновления UI."""

    server_time: AwareDatetime
    today: date
    timezone: str


class FieldError(DTO):
    """Только путь поля и устойчивый код, без input и произвольного сообщения."""

    field: str
    code: str


class Problem(DTO):
    """RFC 9457; type однозначно определяется code, detail безопасен."""

    type: str
    title: str
    status: int
    detail: str
    code: str
    errors: list[FieldError]
    request_id: UUID
    comment_codepoints: int | None = None
