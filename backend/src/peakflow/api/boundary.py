"""HTTP-граница доверия, безопасные ошибки и события без приватного содержимого."""

import json
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response
from starlette.types import ASGIApp

from peakflow.contract.diary import ComparisonSettings
from peakflow.contract.errors import ERRORS, problem_type
from peakflow.contract.reports import ReportParameters
from peakflow.errors import Rejected

# Ограничиваем JSON изменяющих запросов; задержка подсказывает срок повторной сверки.
MAX_MUTATION_BODY_BYTES = 32 * 1024
STORAGE_RETRY_SECONDS = 2

LOG = logging.getLogger("peakflow.events")


def configure_events() -> None:
    """Настроить общий служебный logger; повторная сборка app не добавляет handler."""
    if not LOG.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        LOG.addHandler(handler)
    LOG.setLevel(logging.INFO)
    LOG.propagate = False


def problem(
    code: str,
    request_id: str,
    retry: int | None = None,
    fields: list[dict[str, str]] | None = None,
    comment_codepoints: int | None = None,
) -> JSONResponse:
    """Никакого input, текста исключения, произвольного SQL/SMTP в ответе."""
    response = JSONResponse(
        {
            "type": problem_type(code),
            "title": code,
            "status": ERRORS[code],
            "detail": code,
            "code": code,
            "errors": fields or [],
            "request_id": request_id,
            "comment_codepoints": comment_codepoints,
        },
        status_code=ERRORS[code],
        media_type="application/problem+json",
    )
    if retry is not None:
        response.headers["Retry-After"] = str(retry)
    return response


class PrivateBoundary(BaseHTTPMiddleware):
    """
    Проверять HTTP-границу с собственным набором доверенных hosts приложения.

    Содержимое запроса и исключений не попадает в события или RFC9457-ответы.
    Модель BaseHTTPMiddleware и порядок чтения тела сохраняют прежний транспорт.
    """

    def __init__(self, app: ASGIApp, *, allowed_hosts: frozenset[str], origin: str) -> None:
        """Сохранить неизменяемый набор hosts без соединений и общего состояния."""
        super().__init__(app)
        self.allowed_hosts, self.origin = allowed_hosts, origin

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Проверить Host/Origin/размер, затем добавить приватные заголовки и событие."""
        identity = str(uuid4())
        request.state.request_id = identity
        try:
            if request.url.path.startswith("/api/"):
                if request.headers.get("host") not in self.allowed_hosts:
                    raise Rejected("origin_rejected")
                if request.method not in {"GET", "HEAD"}:
                    if request.headers.get("origin") != self.origin:
                        raise Rejected("origin_rejected")
                    if len(await request.body()) > MAX_MUTATION_BODY_BYTES:
                        raise Rejected("validation_failed")
            response = await call_next(request)
        except Rejected as error:
            response = problem(
                error.code, identity, error.retry, comment_codepoints=error.comment_codepoints
            )
        except DBAPIError as error:
            # Не выводить произвольный driver error/statement/parameters.
            sqlstate = getattr(error.orig, "sqlstate", "")
            code = (
                "operation_in_progress"
                if sqlstate in {"55P03", "40P01", "40001"}
                else "storage_unavailable"
            )
            response = problem(code, identity, STORAGE_RETRY_SECONDS)
        except Exception:
            response = problem("internal_error", identity)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Vary"] = "Cookie"
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; frame-ancestors 'none'"
            )
            # Разрешённый набор: код/случайный ID, без адреса/пути/тела/исключения.
            response.headers["X-Request-ID"] = identity
            LOG.info(
                json.dumps(
                    {
                        "time": datetime.now(UTC).isoformat(),
                        "component": "api",
                        "code": "api_error" if response.status_code >= 400 else "api_completed",
                        "request_id": identity,
                    },
                    separators=(",", ":"),
                )
            )
        return response


async def invalid(request: Request, error: Exception) -> JSONResponse:
    """Вернуть только разрешённые пути полей, без input и текста ошибки DTO."""
    assert isinstance(error, RequestValidationError)
    # Добавляем только имена полей явно выбранных публичных DTO, без ключей из ввода.
    allowed = {
        *ComparisonSettings.model_fields,
        *ReportParameters.model_fields,
        "measurement",
        "date",
        "period",
        "pef",
        "symptoms",
        "comment",
        "timezone",
        "start",
        "end",
        "detail",
        "cursor",
        "settings",
        "confirmation",
        "birth_date",
        "sex",
        "value",
        "cough",
        "breathlessness",
        "wheezing",
        "chest_tightness",
        "email",
        "new_email",
        "password",
        "new_password",
        "current_password",
        "code",
        "recipient",
        "name",
        "tab_id",
        "operation",
        "expected_revision",
        "target_id",
        "kind",
        "captcha",
        "token",
        "permit",
        "operation_id",
        "expires_at",
    }
    fields = [
        {
            "field": ".".join(str(part) for part in item["loc"] if part in allowed) or "body",
            "code": "validation_failed",
        }
        for item in error.errors()
    ]
    return problem("validation_failed", request.state.request_id, fields=fields)


async def unavailable(request: Request, error: Exception) -> JSONResponse:
    """Скрыть детали HTTP-исключения за прежним общим ответом 404."""
    return problem("resource_not_found", request.state.request_id)
