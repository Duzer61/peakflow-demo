"""Сроки, состояния и числовые пределы локальной авторизации."""

from datetime import timedelta
from typing import Literal

# Формат числового кода общий для генератора, DTO и клиентской формы.
OTP_DIGITS = 6
OTP_PATTERN = rf"^[0-9]{{{OTP_DIGITS}}}$"


# Idle отсчитывается от последнего явного действия; абсолютный срок — от входа.
SESSION_IDLE_TTL = timedelta(days=30)
SESSION_ABSOLUTE_TTL = timedelta(days=90)
# Browser связывает вкладки и заявки независимо от срока конкретного входа.
BROWSER_TTL = timedelta(days=90)

# Исчерпание бюджета одной генерации запрещает проверку и отправку её кода.
OTP_MAX_FAILURES = 3
# Заявка может завершиться раньше этого предела. Повтор выдаёт новую генерацию.
OTP_TTL = timedelta(minutes=10)
OTP_RESEND_DELAY = timedelta(seconds=60)

FlowPurpose = Literal["registration", "recovery", "email_change"]
FlowStep = Literal["code", "new_password", "completed", "expired", "cancelled"]
CodeRecipient = Literal["primary", "old", "new"]
# Активные шаги учитываются при допуске, истечении и отзыве заявок.
ACTIVE_FLOW_STEPS: tuple[FlowStep, ...] = ("code", "new_password")
CODE_RECIPIENTS: tuple[CodeRecipient, ...] = ("primary", "old", "new")
# Сроки от создания заявки. После подтверждения recovery начинается отдельный шаг.
FLOW_TTL: dict[FlowPurpose, timedelta] = {
    "registration": timedelta(hours=1),
    "recovery": timedelta(minutes=10),
    "email_change": timedelta(minutes=30),
}
RECOVERY_GRANT_TTL = timedelta(minutes=10)
# Час после завершения или исходного дедлайна нужен для сверки потерянного ответа.
FLOW_STATUS_TTL = timedelta(hours=1)
# Предел на browser и назначение. Retry-After предлагает повторную проверку статуса.
ACTIVE_FLOW_LIMIT = 3
ACTIVE_FLOW_RETRY_SECONDS = 60


# Скользящие бюджеты заданы в числе событий и секундах по каждому субъекту.
PASSWORD_CHECK_WINDOWS = ({"ip": (30, 60)}, {"ip": (200, 3600)})
CODE_MAIL_WINDOW = {"address": (3, 3600), "account": (5, 3600), "ip": (50, 3600)}
CODE_CHECK_WINDOW = {"ip": (60, 900)}
CODE_FAILURE_WINDOW = {"address": (6, 3600), "account": (6, 3600)}
# До закрытия самого длинного окна события нужны для проверки бюджета.
RATE_EVENT_TTL = timedelta(
    seconds=max(
        seconds
        for window in (
            *PASSWORD_CHECK_WINDOWS,
            CODE_MAIL_WINDOW,
            CODE_CHECK_WINDOW,
            CODE_FAILURE_WINDOW,
        )
        for _, seconds in window.values()
    )
)
# Запись субъекта с блокировкой/счётчиками можно убрать только после удаления её событий.
RATE_SUBJECT_IDLE_TTL = timedelta(hours=1)

# Повторные ошибки в окне запускают экспоненциальную паузу от одной секунды.
PASSWORD_FAILURE_WINDOW = timedelta(minutes=15)
PASSWORD_BACKOFF_THRESHOLD = 5
PASSWORD_BACKOFF_MAX_SECONDS = 30
# Ограничивает степень до вычисления, даже если накопленный счётчик очень велик.
PASSWORD_BACKOFF_MAX_EXPONENT = (PASSWORD_BACKOFF_MAX_SECONDS - 1).bit_length()
