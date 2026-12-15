"""Сборка зависимостей приложения и регистрация общей карты HTTP."""

from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from sqlalchemy import Engine
from starlette.exceptions import HTTPException
from starlette.responses import Response

from peakflow.accounts.http import AccountHTTP
from peakflow.admin.http import AdminHTTP
from peakflow.admin.service import AdminService
from peakflow.api.boundary import PrivateBoundary, configure_events, invalid, unavailable
from peakflow.api.transport import Transport
from peakflow.auth.http import AuthHTTP
from peakflow.auth.service import AuthService
from peakflow.comparison.http import ComparisonHTTP
from peakflow.config import LOCAL_API_PORT, LOCAL_HOST, TEST_API_PORT, load_settings
from peakflow.contract.endpoints import API_PREFIX, ENDPOINTS
from peakflow.contract.runtime import RUNTIME_ENDPOINTS
from peakflow.diary.http import DiaryHTTP
from peakflow.diary.service import DiaryService
from peakflow.measurements.http import MeasurementHTTP
from peakflow.operations.entrypoints import OperationService
from peakflow.operations.http import OperationHTTP
from peakflow.release.events import configure_stage_events
from peakflow.reports.http import ReportHTTP
from peakflow.reports.service import ReportService
from peakflow.reports.storage import Storage


def register_routes(app: FastAPI, groups: Iterable[Mapping[str, Callable[..., Response]]]) -> None:
    """Проверить дубли/полноту до регистрации bound methods по общей карте."""
    handlers: dict[str, Callable[..., Response]] = {}
    for group in groups:
        if handlers.keys() & group.keys():
            raise ValueError("Duplicate runtime handlers")
        handlers.update(group)
    if handlers.keys() != RUNTIME_ENDPOINTS:
        raise ValueError("Runtime handlers do not match the API contract")
    for endpoint in ENDPOINTS:
        if endpoint.name in handlers:
            app.add_api_route(
                API_PREFIX + endpoint.path,
                handlers[endpoint.name],
                methods=[endpoint.method.upper()],
                include_in_schema=False,
            )


def utc_now() -> datetime:
    """Прочитать UTC-часы в момент запроса, без общего изменяемого состояния."""
    return datetime.now(UTC)


def install(
    app: FastAPI,
    engine: Engine,
    *,
    test_runtime: bool = False,
    report_storage: Storage | None = None,
) -> None:
    """Собрать app без соединений; AuthService вычисляет dummy Argon2 под общим лимитом."""
    settings = load_settings()
    transport = Transport(settings)
    auth = AuthService(engine, clock=utc_now, settings=settings)
    diary = DiaryService(engine, clock=utc_now)
    operations = OperationService(engine, clock=utc_now)
    groups: list[Mapping[str, Callable[..., Response]]] = [
        AuthHTTP(transport, auth).handlers(),
        AccountHTTP(transport, auth).handlers(),
        AdminHTTP(transport, AdminService(engine, utc_now)).handlers(),
        OperationHTTP(transport, operations).handlers(),
        MeasurementHTTP(transport, diary).handlers(),
        ComparisonHTTP(transport, diary).handlers(),
        DiaryHTTP(transport, diary).handlers(),
        ReportHTTP(
            transport,
            ReportService(engine, clock=utc_now),
            report_storage or Storage(settings.report_directory),
        ).handlers(),
    ]
    if settings.deployed:
        configure_stage_events("api")
    else:
        configure_events()
    allowed_hosts = {urlsplit(settings.origin).netloc}
    if not settings.deployed:
        allowed_hosts.add(f"{LOCAL_HOST}:{LOCAL_API_PORT}")
    if test_runtime:
        allowed_hosts.add(f"{LOCAL_HOST}:{TEST_API_PORT}")
    app.add_middleware(
        PrivateBoundary, allowed_hosts=frozenset(allowed_hosts), origin=settings.origin
    )
    app.add_exception_handler(RequestValidationError, invalid)
    app.add_exception_handler(HTTPException, unavailable)
    register_routes(app, groups)
