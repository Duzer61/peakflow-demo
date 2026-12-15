"""Сроки и допустимые состояния локальной доставки."""

from datetime import timedelta
from typing import Literal

MailKind = Literal["code", "security_notice", "admin_message"]
MailState = Literal["queued", "sending", "accepted", "failed", "unknown", "cancelled", "expired"]
SMTPOutcome = Literal["accepted", "failed", "temporary", "unknown"]

# Начать попытку можно только внутри исходного окна, без продления при повторе.
NOTICE_SEND_WINDOW = timedelta(days=1)
MAIL_SEND_WINDOW: dict[MailKind, timedelta] = {
    "code": timedelta(minutes=2),
    "security_notice": NOTICE_SEND_WINDOW,
    "admin_message": NOTICE_SEND_WINDOW,
}
# После завершения для диагностики остаётся карточка, а отправочный материал удаляется.
MAIL_CARD_TTL = timedelta(hours=2)
# Повторы ограничены исходным send_until. Рост паузы не даёт суточным notices
# исчерпать попытки за полминуты и ограничивает нагрузку при долгом отказе SMTP.
RETRY_SECONDS = 15
RETRY_MAX_SECONDS = 5 * 60
# Ограничиваем и степень, чтобы длительная серия не вычисляла огромные числа.
RETRY_MAX_DOUBLINGS = (RETRY_MAX_SECONDS // RETRY_SECONDS).bit_length()
# Дедлайн claim и hard limit ограничивают одну SMTP-попытку. Cleanup использует
# этот же бюджет для старых записей без сохранённого дедлайна.
ATTEMPT_SECONDS = 30


def retry_delay(attempt: int) -> timedelta:
    """Для завершённой попытки (номер от 1) удваивать паузу до потолка в пять минут."""
    doublings = min(attempt - 1, RETRY_MAX_DOUBLINGS)
    return timedelta(seconds=min(RETRY_SECONDS * 2**doublings, RETRY_MAX_SECONDS))
