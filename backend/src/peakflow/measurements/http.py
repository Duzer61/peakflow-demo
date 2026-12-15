"""Явные HTTP-адаптеры measurements; сборка маршрутов находится в api/bootstrap.py."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import AfterValidator

from peakflow.api.transport import Transport
from peakflow.contract import models as m
from peakflow.diary.service import DiaryService


class MeasurementHTTP:
    """Представлять четыре метода исходников измерений через DiaryService."""

    def __init__(self, transport: Transport, service: DiaryService) -> None:
        """Сохранить зависимости без SQL и регистрации маршрутов."""
        self.transport, self.service = transport, service

    def measurement_create(self, request: Request, body: m.MeasurementCreate) -> JSONResponse:
        """Создать исходник в свободном AM/PM-слоте без перезаписи существующего."""
        return self.transport.respond("measurementCreate", request, body, self.service.handle)

    def measurement(
        self,
        request: Request,
        timezone: Annotated[str, AfterValidator(m.DateRange.known_timezone)] = "UTC",
    ) -> JSONResponse:
        """Прочитать полный собственный исходник и серверное сравнение."""
        return self.transport.respond(
            "measurement", request, m.TodayRequest(timezone=timezone), self.service.handle
        )

    def measurement_update(self, request: Request, body: m.MeasurementUpdate) -> JSONResponse:
        """Изменить либо перенести исходник с проверкой слота и ревизии."""
        return self.transport.respond("measurementUpdate", request, body, self.service.handle)

    def measurement_delete(self, request: Request, body: m.RevisionMutation) -> JSONResponse:
        """Удалить исходник по ревизии; содержимое для Undo остаётся только у клиента."""
        return self.transport.respond("measurementDelete", request, body, self.service.handle)

    def handlers(self) -> dict[str, Callable[..., JSONResponse]]:
        """Вернуть только ручки этой предметной области с явными DTO."""
        return {
            "measurementCreate": self.measurement_create,
            "measurement": self.measurement,
            "measurementUpdate": self.measurement_update,
            "measurementDelete": self.measurement_delete,
        }
