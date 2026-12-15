"""Только извлечение HTTP-контекста, выходной DTO и cookie-ответ."""

from datetime import UTC, datetime
from typing import Any, Protocol

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from peakflow.auth.limits import BROWSER_TTL, SESSION_ABSOLUTE_TTL
from peakflow.config import Settings
from peakflow.contract.endpoints import ENDPOINTS

# Max-Age отсчитывается браузером от получения cookie и задаётся в секундах.
COOKIE_MAX_AGE = {
    "browser": int(BROWSER_TTL.total_seconds()),
    "session": int(SESSION_ABSOLUTE_TTL.total_seconds()),
}


class EntryPoint(Protocol):
    """Сигнатура предметной точки входа; транспорт не выбирает доменный сервис."""

    def __call__(
        self,
        action: str,
        data: dict[str, Any],
        target: str | None,
        cookies: dict[str, str],
        csrf: str,
        origin: str | None,
        ip: str,
        now: datetime,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        """Принять проверенный DTO и контекст запроса; вернуть результат и cookie."""
        ...


class Transport:
    """Сериализовать общую HTTP-форму без engine, Session и доменного диспетчера."""

    def __init__(self, settings: Settings) -> None:
        """Сохранить карту выходных DTO и статусов без I/O."""
        self.cookie_prefix = settings.cookie_prefix
        self.secure_cookie = settings.deployed
        self.endpoints = {endpoint.name: endpoint for endpoint in ENDPOINTS}

    def cookies(self, request: Request) -> dict[str, str]:
        """Извлечь cookies только текущего профиля, включая выдачу PDF."""
        return {name: request.cookies.get(self.cookie_prefix + name, "") for name in COOKIE_MAX_AGE}

    def respond(
        self, name: str, request: Request, body: BaseModel | None, entry: EntryPoint
    ) -> JSONResponse:
        """
        Передать проверенный DTO сценарию и сериализовать ответ по общей карте.

        Транзакцией владеет переданная предметная точка входа. Cookie выдаются только из результата
        текущего вызова: replay не восстанавливает потерянную session-cookie.
        """
        endpoint = self.endpoints[name]
        values = body.model_dump(mode="json") if body else {}
        target = next(iter(request.path_params.values()), None)
        result, cookies = entry(
            endpoint.name,
            values,
            target,
            self.cookies(request),
            request.headers.get("x-csrf-token", ""),
            request.headers.get("origin"),
            request.client.host if request.client else "127.0.0.1",
            datetime.now(UTC),
        )
        # Дополнительная проверка выходного DTO до сериализации.
        if endpoint.response:
            result = endpoint.response.model_validate(result).model_dump(mode="json")
        response = JSONResponse(result, status_code=endpoint.status)
        for name, value in cookies.items():
            if value:
                response.set_cookie(
                    self.cookie_prefix + name,
                    value,
                    max_age=COOKIE_MAX_AGE[name],
                    httponly=True,
                    samesite="lax",
                    path="/",
                    secure=self.secure_cookie,
                )
            else:
                response.delete_cookie(
                    self.cookie_prefix + name,
                    httponly=True,
                    samesite="lax",
                    path="/",
                    secure=self.secure_cookie,
                )
        return response
