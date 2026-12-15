"""Явные HTTP-адаптеры diary; сборка маршрутов находится в api/bootstrap.py."""

from collections.abc import Callable

from fastapi import Request
from fastapi.responses import JSONResponse

from peakflow.api.transport import Transport
from peakflow.contract import models as m
from peakflow.diary.service import DiaryService


class DiaryHTTP:
    """Представлять согласованные today/overview/history чтения через DiaryService."""

    def __init__(self, transport: Transport, service: DiaryService) -> None:
        """Сохранить зависимости без SQL и регистрации маршрутов."""
        self.transport, self.service = transport, service

    def today(self, request: Request, body: m.TodayRequest) -> JSONResponse:
        """Прочитать AM/PM местного сегодня независимо от диапазона обзора."""
        return self.transport.respond("today", request, body, self.service.handle)

    def overview(self, request: Request, body: m.OverviewRequest) -> JSONResponse:
        """Получить согласованные точки, статистику и первые 14 полных дат."""
        return self.transport.respond("overview", request, body, self.service.handle)

    def history(self, request: Request, body: m.HistoryRequest) -> JSONResponse:
        """Продолжить keyset-чтение при прежнем подписанном read-context."""
        return self.transport.respond("history", request, body, self.service.handle)

    def handlers(self) -> dict[str, Callable[..., JSONResponse]]:
        """Вернуть только ручки этой предметной области с явными DTO."""
        return {
            "today": self.today,
            "overview": self.overview,
            "history": self.history,
        }
