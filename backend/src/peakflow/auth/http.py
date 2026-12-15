"""Явные HTTP-адаптеры auth; сборка маршрутов находится в api/bootstrap.py."""

from collections.abc import Callable

from fastapi import Request
from fastapi.responses import JSONResponse

from peakflow.api.transport import Transport
from peakflow.auth.service import AuthService
from peakflow.contract import models as m


class AuthHTTP:
    """Представлять session/activity и auth flows; доступ к дневнику здесь не проходит."""

    def __init__(self, transport: Transport, service: AuthService) -> None:
        """Сохранить зависимости без SQL и регистрации маршрутов."""
        self.transport, self.service = transport, service

    def session(self, request: Request) -> JSONResponse:
        """Получить контекст и профиль без продления idle."""
        return self.transport.respond("session", request, None, self.service.handle)

    def activity(self, request: Request, body: m.Mutation) -> JSONResponse:
        """Подтвердить активность отдельным permit."""
        return self.transport.respond("activity", request, body, self.service.handle)

    def login(self, request: Request, body: m.Login) -> JSONResponse:
        """Выполнить вход с серверной проверкой капчи текущего профиля."""
        return self.transport.respond("login", request, body, self.service.handle)

    def captcha_config(self, request: Request) -> JSONResponse:
        """Передать публичный режим виджета без серверного ключа."""
        return self.transport.respond("captchaConfig", request, None, self.service.handle)

    def registration_config(self, request: Request) -> JSONResponse:
        """Передать публичную доступность регистрации без browser-cookie."""
        return self.transport.respond("registrationConfig", request, None, self.service.handle)

    def logout(self, request: Request, body: m.Mutation) -> JSONResponse:
        """Отозвать текущую сессию."""
        return self.transport.respond("logout", request, body, self.service.handle)

    def registration(self, request: Request, body: m.RegisterStart) -> JSONResponse:
        """Начать регистрацию с конкретным pending-паролем."""
        return self.transport.respond("registration", request, body, self.service.handle)

    def recovery(self, request: Request, body: m.RecoveryStart) -> JSONResponse:
        """Начать внешне одинаковое восстановление доступа."""
        return self.transport.respond("recovery", request, body, self.service.handle)

    def email_change(self, request: Request, body: m.EmailChangeStart) -> JSONResponse:
        """Начать подтверждение обоих адресов после проверки пароля."""
        return self.transport.respond("emailChange", request, body, self.service.handle)

    def registration_address(self, request: Request, body: m.RegisterAddressChange) -> JSONResponse:
        """Исправить адрес в незавершённой регистрации."""
        return self.transport.respond("registrationAddress", request, body, self.service.handle)

    def flow(self, request: Request) -> JSONResponse:
        """Прочитать доступный шаг собственного flow."""
        return self.transport.respond("flow", request, None, self.service.handle)

    def resend(self, request: Request, body: m.FlowResend) -> JSONResponse:
        """Заменить код получателя в исходном сроке flow."""
        return self.transport.respond("resend", request, body, self.service.handle)

    def verify(self, request: Request, body: m.FlowVerify) -> JSONResponse:
        """Потребить код указанного получателя."""
        return self.transport.respond("verify", request, body, self.service.handle)

    def recovery_complete(self, request: Request, body: m.RecoveryComplete) -> JSONResponse:
        """Установить пароль по ограниченному recovery grant."""
        return self.transport.respond("recoveryComplete", request, body, self.service.handle)

    def flow_cancel(self, request: Request, body: m.Mutation) -> JSONResponse:
        """Отменить собственный незавершённый flow."""
        return self.transport.respond("flowCancel", request, body, self.service.handle)

    def handlers(self) -> dict[str, Callable[..., JSONResponse]]:
        """Вернуть только ручки этой предметной области с явными DTO."""
        return {
            "captchaConfig": self.captcha_config,
            "registrationConfig": self.registration_config,
            "session": self.session,
            "activity": self.activity,
            "login": self.login,
            "logout": self.logout,
            "registration": self.registration,
            "recovery": self.recovery,
            "emailChange": self.email_change,
            "registrationAddress": self.registration_address,
            "flow": self.flow,
            "resend": self.resend,
            "verify": self.verify,
            "recoveryComplete": self.recovery_complete,
            "flowCancel": self.flow_cancel,
        }
