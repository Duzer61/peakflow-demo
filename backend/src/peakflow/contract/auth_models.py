"""
DTO профиля и изолированных auth-процессов.

Классовые docstrings становятся Schema.description при штатном экспорте;
их изменение требует перегенерации OpenAPI/типов, даже без изменения полей.
"""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, StrictBool

from peakflow.accounts.roles import AdminRole
from peakflow.auth.limits import OTP_PATTERN, CodeRecipient, FlowPurpose, FlowStep

from .common import (
    DTO,
    DisplayEmail,
    Mutation,
    Name,
    Password,
    Revision,
    RevisionMutation,
    Token,
)


class Profile(DTO):
    """Личная почта возвращается только собственной сессии."""

    id: UUID
    revision: Revision
    email: DisplayEmail
    name: Name | None


class ProfileUpdate(RevisionMutation):
    """Изменение необязательного имени; email отдельным flow."""

    name: Name | None


class SessionState(DTO):
    """Публичный probe не продлевает idle; csrf привязан к контексту браузера."""

    authenticated: bool
    profile: Profile | None
    csrf_token: Token
    admin_role: AdminRole | None = None


class RegistrationConfig(DTO):
    """Публичная доступность регистрации для страниц и формы."""

    registration_enabled: bool


class CaptchaConfig(DTO):
    """Публичные параметры виджета; серверный ключ никогда не возвращается."""

    mode: Literal["local", "smartcaptcha", "disabled"]
    site_key: str | None


class Captcha(DTO):
    """Отсутствие внешнего токена допустимо только при разрешённом серверном режиме."""

    token: Token | None


class Login(Mutation):
    """Пароль не нормализуется и не сохраняется в браузерном хранилище."""

    email: str
    password: Password
    captcha: Captcha


class FlowStart(Mutation):
    """Общие поля начала процесса; сценарии имеют отдельные методы API."""

    tab_id: UUID
    captcha: Captcha


class RegistrationConfirmation(DTO):
    """Две явные отметки и редакции трёх документов из формы."""

    terms_accepted: StrictBool
    data_consent_given: StrictBool
    terms_version: str
    privacy_version: str
    consent_version: str


class RegisterStart(FlowStart):
    """Начало регистрации связывает пароль и подтверждение с конкретной заявкой."""

    email: str
    password: Password
    name: Name | None

    confirmation: RegistrationConfirmation | None = None


class RecoveryStart(FlowStart):
    """Ответ не раскрывает существование аккаунта."""

    email: str


class EmailChangeStart(FlowStart):
    """Текущий пароль и два независимых получателя в одной заявке."""

    current_password: Password
    new_email: str


class CodeTiming(DTO):
    """Срок конкретного кода и повтор для его получателя."""

    expires_at: AwareDatetime
    resend_at: AwareDatetime


class FlowCodes(DTO):
    """Смена почты не объединяет два независимых таймера."""

    primary: CodeTiming | None
    old: CodeTiming | None
    new: CodeTiming | None


class RegisterAddressChange(Mutation):
    """Исправить адрес той же pending-регистрации, сохраняя исходный дедлайн."""

    email: str
    captcha: Captcha


class FlowState(DTO):
    """Минимальный статус требует browser-cookie, а email-change ещё и сессию."""

    id: UUID
    purpose: FlowPurpose
    step: FlowStep
    email: DisplayEmail | None
    new_email: DisplayEmail | None
    old_confirmed: bool
    new_confirmed: bool
    expires_at: AwareDatetime
    codes: FlowCodes
    grant_expires_at: AwareDatetime | None


class FlowResend(Mutation):
    """Замена кода только внутри того же flow/получателя."""

    recipient: CodeRecipient
    captcha: Captcha


class FlowVerify(Mutation):
    """Код строковый и сохраняет ведущие нули."""

    recipient: CodeRecipient
    code: Annotated[str, Field(pattern=OTP_PATTERN)]


class RecoveryComplete(Mutation):
    """Ограниченное разрешение восстанавливается по защищённому flow-контексту."""

    new_password: Password


class PasswordChange(Mutation):
    """Смена текущего пароля атомарна с отзывом и новой сессией."""

    current_password: Password
    new_password: Password


class AccountDelete(Mutation):
    """Немедленный запрет доступа и асинхронная адресная очистка."""

    current_password: Password
