"""Серверная проверка SmartCaptcha без SQL, повторов и вывода токенов."""

import json
import ssl
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from peakflow.config import Settings
from peakflow.errors import Rejected

VALIDATE_URL = "https://smartcaptcha.cloud.yandex.ru/validate"
VALIDATE_TIMEOUT_SECONDS = 5
VALIDATE_MAX_RESPONSE_BYTES = 16 * 1024
CAPTCHA_RETRY_SECONDS = 30
LOCAL_TOKENS = frozenset({"local-success", "local-unavailable"})


class NoRedirect(HTTPRedirectHandler):
    """Не передавать серверный ключ на адрес из перенаправления провайдера."""

    def redirect_request(
        self, req: Request, fp: object, code: int, msg: str, headers: object, newurl: str
    ) -> None:
        """Оставить HTTP-редирект ошибкой проверки, без повторной отправки POST."""
        return None


def verify(settings: Settings, token: str | None, ip: str) -> None:
    """
    Принять только достоверный одноразовый успех с разрешённого host.

    Вызывается вне транзакции. Не-200, испорченный ответ и пустой host не дают
    обхода даже в ограниченном режиме Yandex Cloud. Повтор после потери ответа
    не выполняется: одноразовый токен мог быть уже потреблён провайдером.
    """
    if not token:
        raise Rejected("captcha_unavailable", CAPTCHA_RETRY_SECONDS)
    if token in LOCAL_TOKENS:
        raise Rejected("captcha_rejected")
    request = Request(
        VALIDATE_URL,
        data=urlencode({"secret": settings.captcha_secret, "token": token, "ip": ip}).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    opener = build_opener(NoRedirect(), HTTPSHandler(context=ssl.create_default_context()))
    try:
        with opener.open(request, timeout=VALIDATE_TIMEOUT_SECONDS) as response:
            if response.status != 200:
                raise Rejected("captcha_unavailable", CAPTCHA_RETRY_SECONDS)
            raw = response.read(VALIDATE_MAX_RESPONSE_BYTES + 1)
        if len(raw) > VALIDATE_MAX_RESPONSE_BYTES:
            raise ValueError("oversized response")
        result = json.loads(raw)
        if not isinstance(result, dict) or result.get("status") not in ("ok", "failed"):
            raise ValueError("invalid response")
    except URLError, OSError, ValueError:
        raise Rejected("captcha_unavailable", CAPTCHA_RETRY_SECONDS) from None
    if result["status"] != "ok":
        raise Rejected("captcha_rejected")
    host = result.get("host")
    if not isinstance(host, str) or not host:
        raise Rejected("captcha_unavailable", CAPTCHA_RETRY_SECONDS)
    if host.lower() not in settings.captcha_hosts:
        raise Rejected("captcha_rejected")
