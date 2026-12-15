"""Явные HTTP-адаптеры operations; сборка маршрутов находится в api/bootstrap.py."""

from collections.abc import Callable

from fastapi import Request
from fastapi.responses import JSONResponse

from peakflow.api.transport import Transport
from peakflow.contract import models as m
from peakflow.operations.entrypoints import OperationService


class OperationHTTP:
    """Представлять выдачу permit и чтение receipt через самостоятельные сценарии."""

    def __init__(self, transport: Transport, service: OperationService) -> None:
        """Сохранить зависимости без SQL и регистрации маршрутов."""
        self.transport, self.service = transport, service

    def permit(self, request: Request, body: m.OperationPermitRequest) -> JSONResponse:
        """Выдать permit указанного типа и цели."""
        return self.transport.respond("permit", request, body, self.service.handle)

    def operation(self, request: Request) -> JSONResponse:
        """Прочитать минимальный receipt исходного browser."""
        return self.transport.respond("operation", request, None, self.service.handle)

    def handlers(self) -> dict[str, Callable[..., JSONResponse]]:
        """Вернуть только ручки этой предметной области с явными DTO."""
        return {
            "permit": self.permit,
            "operation": self.operation,
        }
