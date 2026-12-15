"""Mailpit либо явно включённый TLS SMTP с прежней границей неопределённого DATA."""

import smtplib
import ssl
from email.message import EmailMessage
from email.policy import SMTP, SMTPUTF8

from peakflow.auth.email import canonical_email
from peakflow.config import Settings, load_settings
from peakflow.mail.layout import set_message_content
from peakflow.mail.limits import SMTPOutcome

# Таймаут блокирующей операции SMTP короче общего бюджета попытки.
SMTP_TIMEOUT_SECONDS = 5


def rejection_outcome(code: int) -> SMTPOutcome:
    """Разделить явное непринятие на временный и окончательный отказ SMTP."""
    return "temporary" if 400 <= code < 500 else "failed"


def needs_smtputf8(message: EmailMessage) -> bool:
    """Потребовать расширение для не-ASCII адресов конверта, независимо от тела."""
    return not (str(message["From"]) + str(message["To"])).isascii()


def prepare_envelope(smtp: smtplib.SMTP, message: EmailMessage) -> None:
    """Согласовать конверт и SMTPUTF8 до передачи тела; Unicode не транслитерировать."""
    smtp.ehlo_or_helo_if_needed()
    options = []
    if needs_smtputf8(message):
        if not smtp.has_extn("smtputf8") or not smtp.has_extn("8bitmime"):
            raise smtplib.SMTPNotSupportedError("SMTPUTF8 required")
        options = ["SMTPUTF8", "BODY=8BITMIME"]
    code, reply = smtp.mail(str(message["From"]), options=options)
    if code != 250:
        raise smtplib.SMTPSenderRefused(code, reply, str(message["From"]))
    code, reply = smtp.rcpt(str(message["To"]))
    if code not in {250, 251}:
        raise smtplib.SMTPRecipientsRefused({str(message["To"]): (code, reply)})


def delivery_outcome(smtp: smtplib.SMTP, message: EmailMessage) -> SMTPOutcome:
    """Повторить сетевой отказ только до DATA; потеря его ответа неоднозначна."""
    data_started = False
    try:
        # Сериализация до сети не может оставить частично отправленное письмо.
        policy = SMTPUTF8 if needs_smtputf8(message) else SMTP
        wire = message.as_bytes(policy=policy)
        prepare_envelope(smtp, message)
        # Консервативная граница: data() включает и запрос 354, и передачу тела.
        # Без явного ответа отказ внутри этого вызова уже не даёт права на повтор.
        data_started = True
        code, _ = smtp.data(wire)
        return "accepted" if code == 250 else rejection_outcome(code)
    except smtplib.SMTPRecipientsRefused as error:
        codes = [value[0] for value in error.recipients.values()]
        return "temporary" if codes and all(400 <= code < 500 for code in codes) else "failed"
    except smtplib.SMTPResponseException as error:
        return rejection_outcome(error.smtp_code)
    except smtplib.SMTPNotSupportedError, UnicodeError, ValueError:
        return "failed" if not data_started else "unknown"
    except smtplib.SMTPServerDisconnected, OSError:
        return "unknown" if data_started else "temporary"
    except Exception:
        return "unknown"


def prepare_message(payload: dict[str, str | None], settings: Settings) -> EmailMessage:
    """Собрать письмо из шаблонов, не открывая сеть и сохраняя адрес в конверте."""
    address = payload.get("address") or ""
    if any(c in address for c in "\r\n"):
        raise ValueError("invalid recipient")
    address, _ = canonical_email(address)
    if settings.smtp_mode == "mailpit" and not address.endswith("@example.invalid"):
        raise ValueError("synthetic recipients only")
    message = EmailMessage()
    message["From"] = canonical_email(settings.smtp_sender)[0]
    message["To"] = address
    set_message_content(message, payload)
    return message


def connection(settings: Settings) -> smtplib.SMTP:
    """Открыть явно выбранный SMTP; SMTPS всегда проверяет цепочку и имя сертификата."""
    if settings.smtp_mode == "tls":
        return smtplib.SMTP_SSL(
            *settings.smtp_address,
            timeout=SMTP_TIMEOUT_SECONDS,
            context=ssl.create_default_context(),
        )
    return smtplib.SMTP(*settings.smtp_address, timeout=SMTP_TIMEOUT_SECONDS)


def authenticate(smtp: smtplib.SMTP, settings: Settings) -> None:
    """Передать учётные данные только после проверенного TLS, без plaintext fallback."""
    if settings.smtp_mode == "mailpit":
        return
    code, reply = smtp.ehlo()
    if code != 250:
        raise smtplib.SMTPHeloError(code, reply)
    if settings.smtp_mode == "starttls":
        smtp.starttls(context=ssl.create_default_context())
        code, reply = smtp.ehlo()
        if code != 250:
            raise smtplib.SMTPHeloError(code, reply)
    smtp.login(settings.smtp_username, settings.smtp_password)


def send(payload: dict[str, str | None]) -> SMTPOutcome:
    """Классифицировать попытку; QUIT не меняет уже известный исход DATA."""
    settings = load_settings()
    try:
        message = prepare_message(payload, settings)
    except ValueError, UnicodeError:
        return "failed"
    outcome: SMTPOutcome | None = None
    try:
        with connection(settings) as smtp:
            authenticate(smtp, settings)
            outcome = delivery_outcome(smtp, message)
    except smtplib.SMTPNotSupportedError, ssl.SSLCertVerificationError:
        return outcome or "failed"
    except smtplib.SMTPResponseException as error:
        return outcome or rejection_outcome(error.smtp_code)
    except smtplib.SMTPServerDisconnected, OSError:
        # До DATA тело не передано. После DATA сохраняем установленный результат,
        # даже если закрытие соединения закончилось сбоем.
        return outcome or "temporary"
    except Exception:
        return outcome or "unknown"
    return outcome
