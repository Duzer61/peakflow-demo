"""Политика капчи и её SQL-учёт в транзакциях координатора, без HTTPS/commit."""

from datetime import datetime
from typing import Any

from peakflow.auth.captcha import CAPTCHA_RETRY_SECONDS
from peakflow.config import Settings
from peakflow.db.queries import SERVICE_CONTROL_ID, Queries
from peakflow.errors import Rejected


def disabled(repo: Queries, now: datetime) -> bool:
    """Прочитать действующий операторский срок без продления или собственного lock."""
    control = repo.one(
        "SELECT captcha_disabled_until FROM service_control WHERE id=:id", id=SERVICE_CONTROL_ID
    )
    return bool(
        control and control["captcha_disabled_until"] and control["captcha_disabled_until"] > now
    )


def public_config(settings: Settings, repo: Queries, now: datetime) -> dict[str, Any]:
    """Раскрыть режим и публичный ключ; секрет провайдера не входит в ответ."""
    is_disabled = disabled(repo, now)
    return {
        "mode": "disabled" if is_disabled else settings.captcha_mode,
        "site_key": settings.captcha_site_key
        if not is_disabled and settings.captcha_mode == "smartcaptcha"
        else None,
    }


def require_captcha(
    settings: Settings,
    repo: Queries,
    now: datetime,
    token: str | None,
    *,
    verified: bool = False,
) -> None:
    """
    Потребовать серверный успех или ещё действующее операторское исключение.

    verified задаёт только координатор после HTTPS и commit учёта U. Пропуск
    сети из-за отключения таким доказательством не является: срок читается снова
    в каждой точке политики, сохраняя приоритет отказов конкретного сценария.
    """
    if verified:
        return
    if disabled(repo, now):
        return
    if settings.captcha_mode == "smartcaptcha":
        raise Rejected("captcha_rejected")
    if token == "local-unavailable" or token is None:
        raise Rejected("captcha_unavailable", CAPTCHA_RETRY_SECONDS)
    if token != "local-success":
        raise Rejected("captcha_rejected")


def record_success(repo: Queries) -> None:
    """
    Атомарно увеличить накопительный счётчик одной успешной реальной проверки.

    Координатор коммитит U отдельно от auth. Каждый фактический успех учитывается,
    включая конкурентные validate одного permit до появления receipt; это не биллинг.
    """
    repo.execute("UPDATE captcha_usage SET successful=successful+1")
