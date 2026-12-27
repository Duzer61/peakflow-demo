"""HTTP-маршруты админки и их входные DTO."""

from collections.abc import Callable
from uuid import UUID

from fastapi import Request
from fastapi.responses import JSONResponse

from peakflow.activity.limits import DEFAULT_PERIOD, ActivityPeriod
from peakflow.admin.service import AdminService
from peakflow.api.transport import Transport
from peakflow.contract import admin as dto


class AdminHTTP:
    """Передать запросы предметным сценариям через общий приватный транспорт."""

    def __init__(self, transport: Transport, service: AdminService) -> None:
        """Сохранить зависимости без SQL."""
        self.transport, self.service = transport, service

    def overview(
        self, request: Request, period_days: ActivityPeriod = DEFAULT_PERIOD
    ) -> JSONResponse:
        """Прочитать показатели и последний массовый запуск."""
        return self.transport.respond(
            "adminOverview", request, dto.AdminPeriod(period_days=period_days), self.service.handle
        )

    def users(self, request: Request, body: dto.AdminUsersQuery) -> JSONResponse:
        """Получить страницу по фильтру и порядку."""
        return self.transport.respond("adminUsers", request, body, self.service.handle)

    def user(
        self, request: Request, account_id: UUID, period_days: ActivityPeriod = DEFAULT_PERIOD
    ) -> JSONResponse:
        """Прочитать карточку одного аккаунта."""
        return self.transport.respond(
            "adminUser", request, dto.AdminPeriod(period_days=period_days), self.service.handle
        )

    def journal(self, request: Request, body: dto.AdminPage) -> JSONResponse:
        """Получить страницу журнала."""
        return self.transport.respond("adminJournal", request, body, self.service.handle)

    def role(self, request: Request, account_id: UUID, body: dto.AdminRoleChange) -> JSONResponse:
        """Изменить назначение администратора."""
        return self.transport.respond("adminRole", request, body, self.service.handle)

    def quota(self, request: Request, account_id: UUID, body: dto.AdminQuotaChange) -> JSONResponse:
        """Изменить освобождение от PDF-квот."""
        return self.transport.respond("adminQuota", request, body, self.service.handle)

    def delete(self, request: Request, account_id: UUID, body: dto.AdminDelete) -> JSONResponse:
        """Удалить подтверждённую обычную цель."""
        return self.transport.respond("adminDelete", request, body, self.service.handle)

    def preview(self, request: Request, body: dto.AdminMailDraft) -> JSONResponse:
        """Подписать предпросмотр без постановки в очередь."""
        return self.transport.respond("adminMailPreview", request, body, self.service.handle)

    def confirm(self, request: Request, body: dto.AdminMailConfirm) -> JSONResponse:
        """Принять письмо либо вернуть новый предпросмотр."""
        return self.transport.respond("adminMailConfirm", request, body, self.service.handle)

    def mail_result(self, request: Request, operation_id: UUID) -> JSONResponse:
        """Сверить принятие или прочитать итог после потери ответа."""
        return self.transport.respond("adminMailResult", request, None, self.service.handle)

    def handlers(self) -> dict[str, Callable[..., JSONResponse]]:
        """Вернуть именованные точки входа общей карты API."""
        return {
            "adminOverview": self.overview,
            "adminUsers": self.users,
            "adminUser": self.user,
            "adminJournal": self.journal,
            "adminRole": self.role,
            "adminQuota": self.quota,
            "adminDelete": self.delete,
            "adminMailPreview": self.preview,
            "adminMailConfirm": self.confirm,
            "adminMailResult": self.mail_result,
        }
