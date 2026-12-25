"""Минимальные неизменяемые входы операций без cookie, паролей и строк accounts."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

# Назначение входит в подписанный permit и в публичный запрос его выдачи.
OperationKind = Literal[
    "measurement_create",
    "measurement_update",
    "measurement_delete",
    "comparison_update",
    "profile_update",
    "report_create",
    "password_change",
    "account_delete",
    "login",
    "flow_start",
    "flow_resend",
    "flow_verify",
    "flow_complete",
    "flow_cancel",
    "flow_address_change",
    "logout",
    "session_activity",
]

# Эти разрешения нельзя выдать без аккаунта, от имени которого действует интерфейс.
ACCOUNT_BOUND_KINDS: frozenset[OperationKind] = frozenset(
    {
        "measurement_create",
        "measurement_update",
        "measurement_delete",
        "comparison_update",
        "profile_update",
        "report_create",
        "password_change",
        "account_delete",
        "logout",
        "session_activity",
    }
)


@dataclass(frozen=True)
class OperationContext:
    """Права на конкретном шаге транзакции; после эффекта создаётся заново."""

    browser_id: UUID
    account_id: UUID | None
    security_revision: int | None
    now: datetime


@dataclass(frozen=True, repr=False)
class Permit:
    """Проверенное разрешение с digest смысла запроса, без исходного payload."""

    operation_id: str
    account_id: str | None
    kind: OperationKind
    target_id: str | None
    expires_at: datetime
    request_digest: bytes


@dataclass(frozen=True)
class ReceiptDetails:
    """Результат эффекта; предметные ревизии определяет вызывающий сценарий."""

    resource_id: UUID | None = None
    resource_revision: int | None = None
    measurements_revision: int | None = None
    comparison_revision: int | None = None
