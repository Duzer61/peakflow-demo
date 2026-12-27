"""Закрытые DTO административного API без содержимого дневника."""

from typing import Annotated, Literal, Self
from unicodedata import category
from uuid import UUID

from pydantic import AwareDatetime, Field, field_validator, model_validator

from peakflow.accounts.roles import AccountRole
from peakflow.activity.limits import DEFAULT_PERIOD, ActivityPeriod
from peakflow.admin.limits import JournalKind
from peakflow.auth.email import EMAIL_DOMAIN_MAX_ASCII_CHARS, EMAIL_LOCAL_PART_MAX_BYTES

from .common import DTO, DisplayEmail, Password, Token

BROADCAST_PHRASE = "ОТПРАВИТЬ ВСЕМ"
MAIL_SUBJECT_MAX = 200
MAIL_BODY_MAX = 4000
CONFIRMED_ADDRESS_MAX = EMAIL_LOCAL_PART_MAX_BYTES + 1 + EMAIL_DOMAIN_MAX_ASCII_CHARS
MAX_ADMIN_PAGE_NUMBER = 2**31 - 1
type UserSort = Literal[
    "created_at", "last_login_at", "activity_at", "measurements", "measurements_added", "role"
]
type Direction = Literal["asc", "desc"]
type Address = Annotated[str, Field(min_length=1, max_length=CONFIRMED_ADDRESS_MAX)]


class AdminPage(DTO):
    """Номер страницы в списке ограниченного размера."""

    page: Annotated[int, Field(strict=True, ge=1, le=MAX_ADMIN_PAGE_NUMBER)] = 1


class AdminPeriod(DTO):
    """Общее окно для административных показателей."""

    period_days: ActivityPeriod = DEFAULT_PERIOD


class AdminUsersQuery(AdminPage, AdminPeriod):
    """Поиск по email или UUID, фильтр PDF-права и порядок списка."""

    search: Annotated[str, Field(max_length=CONFIRMED_ADDRESS_MAX)] = ""
    sort: UserSort = "created_at"
    direction: Direction = "desc"
    quota_exempt_only: bool = False


class AdminUser(DTO):
    """Даты и счётчики аккаунта без содержимого записей."""

    id: UUID
    email: DisplayEmail
    email_verified: bool
    created_at: AwareDatetime
    last_login_at: AwareDatetime | None
    activity_at: AwareDatetime | None
    measurements: int
    measurements_added: int
    role: AccountRole


class AdminUsers(DTO):
    """Страница пользователей с признаком продолжения."""

    users: list[AdminUser]
    has_next: bool


class AdminTarget(DTO):
    """Точный адрес подтверждённой цели из карточки."""

    email: Address


class AdminProtectedTarget(AdminTarget):
    """Пароль принадлежит действующему исполнителю."""

    current_password: Password


class AdminDelete(AdminProtectedTarget):
    """Явное подтверждение удаления показанной цели."""

    confirmed: Literal[True]


class AdminRoleChange(AdminProtectedTarget):
    """Владелец может назначить admin или отозвать это назначение."""

    role: Literal["user", "admin"]


class AdminQuotaChange(AdminTarget):
    """Единое освобождение от действующих квот PDF."""

    enabled: bool


class AdminChanged(DTO):
    """Подтверждение синхронного действия без персональных данных."""

    applied: Literal[True] = True


class AdminMailDraft(DTO):
    """Письмо в plain text, отсутствие цели означает всю аудиторию."""

    subject: Annotated[str, Field(min_length=1, max_length=MAIL_SUBJECT_MAX)]
    body: Annotated[str, Field(min_length=1, max_length=MAIL_BODY_MAX)]
    target_id: UUID | None

    @field_validator("subject")
    @classmethod
    def plain_subject(cls, value: str) -> str:
        """Отклонить пустую тему и управляющие символы в заголовке SMTP."""
        if not value.strip() or any(category(char) in {"Cc", "Zl", "Zp"} for char in value):
            raise ValueError("invalid_subject")
        return value

    @field_validator("body")
    @classmethod
    def plain_body(cls, value: str) -> str:
        """Не принимать пустые письма или NUL в тексте."""
        if not value.strip() or "\x00" in value:
            raise ValueError("invalid_body")
        return value


class AdminMailPreview(DTO):
    """Идентификатор и подписанная сверка содержания и состава для подтверждения."""

    operation_id: UUID
    token: Token
    count: int
    email: DisplayEmail | None
    subject: str
    body: str


class AdminMailConfirm(AdminMailDraft):
    """Повторить тот же черновик и передать проверку из предпросмотра."""

    token: Token
    phrase: Annotated[str, Field(max_length=len(BROADCAST_PHRASE))] | None = None
    current_password: Password | None = None


class AdminMailCounts(DTO):
    """Каждый получатель учитывается ровно в одном из пяти состояний."""

    total: int
    pending: int
    accepted: int
    failed: int
    unknown: int
    skipped: int


class AdminJournalEntry(DTO):
    """Итог действия с устойчивыми UUID, без адресов или содержимого письма."""

    id: UUID
    occurred_at: AwareDatetime
    kind: JournalKind
    source: Literal["admin", "terminal"]
    actor_id: UUID | None
    target_id: UUID | None
    old_role: AccountRole | None
    new_role: AccountRole | None
    pdf_exempt: bool | None
    mail: AdminMailCounts | None


class AdminUserCard(AdminUser):
    """Разбивка активности, PDF-право и последнее письмо."""

    measurements_updated: int
    measurements_deleted: int
    reports_ready: int
    report_quota_exempt: bool
    last_mail: AdminJournalEntry | None


class AdminJournal(DTO):
    """Страница журнала из 90-дневного окна."""

    entries: list[AdminJournalEntry]
    has_next: bool


class AdminOverview(DTO):
    """Показатели живых аккаунтов и последнее состояние массовой рассылки."""

    total: int
    registrations: int
    active_users: int
    logins: int
    tracking_started_at: AwareDatetime | None
    broadcast: AdminJournalEntry | None
    captcha_successful: int


class AdminMailConfirmation(DTO):
    """Обновлённый предпросмотр или принятая операция, включая повтор запроса."""

    preview: AdminMailPreview | None = None
    operation: AdminJournalEntry | None = None

    @model_validator(mode="after")
    def one_result(self) -> Self:
        """Различить повторный предпросмотр и принятую операцию."""
        if (self.preview is None) == (self.operation is None):
            raise ValueError("expected_preview_or_operation")
        return self
