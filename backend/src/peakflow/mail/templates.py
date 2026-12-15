"""Русские и английские тексты встроенных писем сервиса."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from peakflow.auth.limits import OTP_TTL
from peakflow.branding import BRAND_EN, BRAND_RU

type TemplateName = Literal[
    "registration_code",
    "recovery_code",
    "old_email_code",
    "new_email_code",
    "password_changed",
    "password_reset",
    "email_changed",
    "account_deleted",
]

CODE_LABEL_RU = "Код"
CODE_LABEL_EN = "Code"
CODE_VALIDITY_MINUTES = OTP_TTL // timedelta(minutes=1)
CODE_ADVICE_RU = (
    f"Код действует до {CODE_VALIDITY_MINUTES} минут с момента выдачи. "
    "Никому его не сообщайте. Если вы не запрашивали код, проигнорируйте это письмо."
)
CODE_ADVICE_EN = (
    f"The code is valid for up to {CODE_VALIDITY_MINUTES} minutes after it was issued. "
    "Keep it private. If you did not request a code, ignore this email."
)
SECURITY_ADVICE_RU = (
    f"Если вы этого не делали, защитите свою почту и обратитесь в поддержку «{BRAND_RU}»."
)
SECURITY_ADVICE_EN = (
    f"If you did not make this change, secure your email account and contact {BRAND_EN} support."
)

# Сохраняет прежнюю запасную тему для писем с заданным вручную текстом.
DEFAULT_SUBJECT = f"{BRAND_RU} - Подтверждение / {BRAND_EN} - Confirmation"
# Старый worker при откате прочитает прежние поля уведомления об удалении.
ACCOUNT_DELETED_SUBJECT = f"{BRAND_RU} - Аккаунт удалён / {BRAND_EN} - Account deleted"
ACCOUNT_DELETED_BODY = (
    f"Ваш аккаунт в сервисе «{BRAND_RU}» удалён.\n\nYour {BRAND_EN} account has been deleted."
)


@dataclass(frozen=True)
class Copy:
    """Заголовки и абзацы одного события для обеих MIME-версий письма."""

    title_ru: str
    title_en: str
    detail_ru: str
    detail_en: str
    advice_ru: str = ""
    advice_en: str = ""

    @property
    def subject(self) -> str:
        """Собрать тему без кода и данных аккаунта."""
        return f"{BRAND_RU} - {self.title_ru} / {BRAND_EN} - {self.title_en}"


TEMPLATES: dict[str, Copy] = {
    "registration_code": Copy(
        "Код регистрации",
        "Sign-up code",
        f"Введите этот код в форме регистрации «{BRAND_RU}», "
        "чтобы подтвердить адрес электронной почты.",
        f"Enter this code in the {BRAND_EN} sign-up form to verify your email address.",
    ),
    "recovery_code": Copy(
        "Код восстановления",
        "Password reset code",
        "Введите этот код в форме восстановления доступа, чтобы задать новый пароль.",
        "Enter this code in the account recovery form to set a new password.",
    ),
    "old_email_code": Copy(
        "Код для прежнего адреса",
        "Code for your old email",
        "В форме смены электронной почты введите этот код в поле для прежнего адреса.",
        "In the email change form, enter this code in the field for your old email address.",
    ),
    "new_email_code": Copy(
        "Код для нового адреса",
        "Code for your new email",
        "В форме смены электронной почты введите этот код в поле для нового адреса.",
        "In the email change form, enter this code in the field for your new email address.",
    ),
    "password_changed": Copy(
        "Пароль изменён",
        "Password changed",
        f"Пароль вашего аккаунта в сервисе «{BRAND_RU}» изменён в настройках.",
        f"Your {BRAND_EN} password was changed in account settings.",
        SECURITY_ADVICE_RU,
        SECURITY_ADVICE_EN,
    ),
    "password_reset": Copy(
        "Пароль сброшен",
        "Password reset",
        f"Для вашего аккаунта в сервисе «{BRAND_RU}» задан новый пароль "
        "через восстановление доступа.",
        f"A new password was set for your {BRAND_EN} account using account recovery.",
        SECURITY_ADVICE_RU,
        SECURITY_ADVICE_EN,
    ),
    "email_changed": Copy(
        "Адрес электронной почты изменён",
        "Email address changed",
        f"Для входа в сервис «{BRAND_RU}» теперь используйте новый адрес.",
        f"Use your new email address to sign in to {BRAND_EN}.",
        SECURITY_ADVICE_RU,
        SECURITY_ADVICE_EN,
    ),
    "account_deleted": Copy(
        "Аккаунт удалён",
        "Account deleted",
        f"Ваш аккаунт в сервисе «{BRAND_RU}» удалён. Доступ к дневнику закрыт.",
        f"Your {BRAND_EN} account was deleted. You can no longer access your diary.",
    ),
}

# Ранее поставленные в очередь письма могут не содержать имя шаблона.
GENERIC_CODE = Copy(
    "Код подтверждения",
    "Confirmation code",
    f"Введите этот код в открытой форме сервиса «{BRAND_RU}».",
    f"Enter this code in the {BRAND_EN} form you have open.",
)
GENERIC_SECURITY = Copy(
    "Изменение безопасности аккаунта",
    "Account security update",
    f"Настройки безопасности вашего аккаунта в сервисе «{BRAND_RU}» изменились.",
    f"The security settings for your {BRAND_EN} account were updated.",
    SECURITY_ADVICE_RU,
    SECURITY_ADVICE_EN,
)
