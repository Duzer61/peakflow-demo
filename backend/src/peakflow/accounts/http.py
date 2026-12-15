"""Явные HTTP-адаптеры accounts; сборка маршрутов находится в api/bootstrap.py."""

from collections.abc import Callable

from fastapi import Request
from fastapi.responses import JSONResponse

from peakflow.api.transport import Transport
from peakflow.auth.service import AuthService
from peakflow.contract import models as m


class AccountHTTP:
    """Представлять профиль и смену пароля через существующие account-сценарии."""

    def __init__(self, transport: Transport, service: AuthService) -> None:
        """Сохранить зависимости без SQL и регистрации маршрутов."""
        self.transport, self.service = transport, service

    def account(self, request: Request) -> JSONResponse:
        """Прочитать профиль действующего аккаунта."""
        return self.transport.respond("account", request, None, self.service.handle)

    def profile_update(self, request: Request, body: m.ProfileUpdate) -> JSONResponse:
        """Изменить имя с проверкой ревизии и permit."""
        return self.transport.respond("profileUpdate", request, body, self.service.handle)

    def password_change(self, request: Request, body: m.PasswordChange) -> JSONResponse:
        """Сменить пароль с отзывом прежних сессий."""
        return self.transport.respond("passwordChange", request, body, self.service.handle)

    def account_delete(self, request: Request, body: m.AccountDelete) -> JSONResponse:
        """Удалить аккаунт после проверки текущего пароля и permit."""
        return self.transport.respond("accountDelete", request, body, self.service.handle)

    def handlers(self) -> dict[str, Callable[..., JSONResponse]]:
        """Вернуть только ручки этой предметной области с явными DTO."""
        return {
            "account": self.account,
            "accountDelete": self.account_delete,
            "profileUpdate": self.profile_update,
            "passwordChange": self.password_change,
        }
