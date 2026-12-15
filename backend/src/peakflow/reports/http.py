"""Предметный HTTP-адаптер статусов PDF и защищённой файловой выдачи."""

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from fastapi import Request
from starlette.responses import Response

from peakflow.api.boundary import problem
from peakflow.api.transport import Transport
from peakflow.contract.reports import ReportRequest
from peakflow.reports.download import Unsatisfied, download
from peakflow.reports.service import ReportService
from peakflow.reports.storage import Storage


class ReportHTTP:
    """Связать DTO и сервис без передачи SQL/медицинской логики транспорту."""

    def __init__(self, transport: Transport, service: ReportService, storage: Storage) -> None:
        """Сохранить зависимости одного app без SQL/брокера."""
        self.transport, self.service, self.storage = transport, service, storage

    def handlers(self) -> dict[str, Callable[..., Response]]:
        """Предоставить маршруты общей карте контракта."""
        return {
            "reportCreate": self.create,
            "reportCurrent": self.current,
            "report": self.status,
            "reportDownloaded": self.downloaded,
            "reportFile": self.file,
            "reportFileHead": self.head,
        }

    def create(self, request: Request, body: ReportRequest) -> Response:
        """Принять параметры и permit; превышение бюджета передаёт только числа."""
        return self.transport.respond("reportCreate", request, body, self.service.handle)

    def current(self, request: Request) -> Response:
        """Восстановить собственную последнюю доступную карточку без продления idle."""
        return self.transport.respond("reportCurrent", request, None, self.service.handle)

    def status(self, request: Request, report_id: UUID) -> Response:
        """Прочитать только owner-scoped карточку."""
        return self.transport.respond("report", request, None, self.service.handle)

    def downloaded(self, request: Request, report_id: UUID) -> Response:
        """Принять CSRF-защищённое подтверждение после передачи файла браузеру."""
        return self.transport.respond("reportDownloaded", request, None, self.service.handle)

    def response(self, request: Request, report_id: UUID, head: bool) -> Response:
        """Открыть inode и слот до отдачи ответа, HEAD не резервирует тело."""
        try:
            result = download(
                self.service.engine,
                self.storage,
                report_id,
                self.transport.cookies(request),
                datetime.now(UTC),
                request.headers.get("range"),
                head,
                clock=utc_now,
            )
        except Unsatisfied as error:
            response = problem(error.code, request.state.request_id)
            response.headers["Content-Range"] = f"bytes */{error.size}"
            return response
        return (
            Response(headers=result, media_type="application/pdf")
            if isinstance(result, dict)
            else result
        )

    def file(self, request: Request, report_id: UUID) -> Response:
        """Начать полный GET либо одиночный Range с новыми проверками прав."""
        return self.response(request, report_id, False)

    def head(self, request: Request, report_id: UUID) -> Response:
        """Вернуть только метаданные доступного файла."""
        return self.response(request, report_id, True)


def utc_now() -> datetime:
    """Проверять срок после ожидания service lock, а не по началу HTTP-запроса."""
    return datetime.now(UTC)
