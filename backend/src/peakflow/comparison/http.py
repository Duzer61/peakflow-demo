"""Явные HTTP-адаптеры comparison; сборка маршрутов находится в api/bootstrap.py."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import AfterValidator

from peakflow.api.transport import Transport
from peakflow.contract import models as m
from peakflow.diary.service import DiaryService


class ComparisonHTTP:
    """Представлять параметры, preview и apply через существующие сценарии дневника."""

    def __init__(self, transport: Transport, service: DiaryService) -> None:
        """Сохранить зависимости без SQL и регистрации маршрутов."""
        self.transport, self.service = transport, service

    def comparison(
        self,
        request: Request,
        timezone: Annotated[str, AfterValidator(m.DateRange.known_timezone)] = "UTC",
    ) -> JSONResponse:
        """Прочитать действующую настройку и рассчитанную на местную дату основу."""
        return self.transport.respond(
            "comparison", request, m.TodayRequest(timezone=timezone), self.service.handle
        )

    def comparison_preview(
        self, request: Request, body: m.ComparisonPreviewRequest
    ) -> JSONResponse:
        """Показать прежнюю и предложенную основы с MAC подтверждения."""
        return self.transport.respond("comparisonPreview", request, body, self.service.handle)

    def comparison_apply(self, request: Request, body: m.ComparisonApply) -> JSONResponse:
        """Атомарно применить подтверждённые настройки с permit и CAS ревизии."""
        return self.transport.respond("comparisonApply", request, body, self.service.handle)

    def handlers(self) -> dict[str, Callable[..., JSONResponse]]:
        """Вернуть только ручки этой предметной области с явными DTO."""
        return {
            "comparison": self.comparison,
            "comparisonPreview": self.comparison_preview,
            "comparisonApply": self.comparison_apply,
        }
