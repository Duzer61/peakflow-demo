"""ASGI-сборка локального приложения без автоматических миграций."""

from fastapi import FastAPI
from sqlalchemy import Engine, create_engine

from peakflow.api.bootstrap import install
from peakflow.api.maintenance_gate import MaintenanceGate
from peakflow.branding import BRAND_EN
from peakflow.config import API_IDLE_TRANSACTION_TIMEOUT_MS, POSTGRES_BOUNDED_OPTIONS, load_settings
from peakflow.reports.storage import Storage
from peakflow.runtime_files import PUBLIC_RUNTIME
from peakflow.security.encryption import mail_payload_key
from peakflow.security.primitives import auth_key


def health() -> dict[str, str]:
    """Подтвердить загрузку ASGI без проверки внешних сервисов."""
    return {"status": "bootstrap"}


def create_app(*, engine: Engine | None = None, report_storage: Storage | None = None) -> FastAPI:
    """Проверить файлы рабочего API до старта, затем собрать app без соединений."""
    settings = load_settings()
    if settings.runtime == PUBLIC_RUNTIME:
        if auth_key() == mail_payload_key():
            raise ValueError("Public auth and mail payload keys must differ")
        if settings.captcha_mode != "smartcaptcha":
            raise ValueError("Public API requires SmartCaptcha")
    app = FastAPI(title=BRAND_EN, docs_url=None, redoc_url=None, openapi_url=None)

    app.add_api_route("/healthz", health, methods=["GET"], include_in_schema=False)

    install(
        app,
        engine
        if engine is not None
        else create_engine(
            settings.database_url,
            hide_parameters=True,
            echo=False,
            connect_args={
                "options": (
                    f"{POSTGRES_BOUNDED_OPTIONS} "
                    f"-cidle_in_transaction_session_timeout={API_IDLE_TRANSACTION_TIMEOUT_MS}"
                )
            },
        ),
        test_runtime=settings.runtime == "test",
        report_storage=report_storage,
    )
    if settings.gate_directory is not None:
        app.add_middleware(MaintenanceGate, directory=settings.gate_directory)
    return app
