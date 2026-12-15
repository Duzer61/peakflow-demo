"""Закрывать новые API-запросы на время выпуска, удерживая принятые потоки."""

from pathlib import Path
from uuid import uuid4

from starlette.types import ASGIApp, Receive, Scope, Send

from peakflow.api.boundary import problem
from peakflow.release.gate import HTTP_GATE, admit

MAINTENANCE_RETRY_SECONDS = 30


class MaintenanceGate:
    """Держать барьер до окончания всего ASGI-вызова, включая StreamingResponse."""

    def __init__(self, app: ASGIApp, directory: Path) -> None:
        """Сохранить путь выделенного контура без открытия файлов."""
        self.app, self.directory = app, directory

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Отклонить новый API-запрос до входа в сценарий и чтения тела."""
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        with admit(self.directory, HTTP_GATE) as accepted:
            if accepted:
                await self.app(scope, receive, send)
            else:
                response = problem("maintenance", str(uuid4()), MAINTENANCE_RETRY_SECONDS)
                response.headers["Cache-Control"] = "no-store"
                await response(scope, receive, send)
