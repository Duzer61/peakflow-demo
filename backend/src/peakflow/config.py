"""Единая конфигурация локальных, синтетических и рабочего профилей."""

import re
from dataclasses import dataclass, field, replace
from os import environ
from pathlib import Path
from typing import Literal, cast

from peakflow.runtime_files import (
    POSTBOX_FILE,
    POSTGRES_FILE,
    POSTGRES_PASSWORD_NAME,
    PUBLIC_RUNTIME,
    SMARTCAPTCHA_FILE,
    read_runtime_env,
    runtime_hex,
)

# Loopback-адреса локальных ролей. Origin задаёт также доверенный веб-host.
LOCAL_HOST = "127.0.0.1"
LOCAL_WEB_PORT = 5173
LOCAL_ORIGIN = f"http://{LOCAL_HOST}:{LOCAL_WEB_PORT}"
LOCAL_API_PORT = 8000
TEST_API_PORT = 8001
DEVELOPMENT_SMTP_PORT = 51025
TEST_SMTP_PORT = 51026
TEST_MAILPIT_WEB_PORT = 58026
# Ручная проверка использует постоянный PG development, но другую БД и Redis DB.
LOCAL_POSTGRES_PORT = 55431
TEST_POSTGRES_PORT = 55432
REVIEW_DATABASE_NAME = "peakflow_review"
REVIEW_WEB_PORT = 5174
REVIEW_REDIS_DATABASE = 2
REVIEW_COOKIE_PREFIX = "pf-review-"
SMTP_STARTTLS_PORT = 587
SMTP_TLS_PORT = 465

# Верхние границы SQL и ожидания блокировки для коротких запросов сервиса.
POSTGRES_STATEMENT_TIMEOUT_MS = 5_000
POSTGRES_LOCK_TIMEOUT_MS = 2_000
POSTGRES_BOUNDED_OPTIONS = (
    f"-cstatement_timeout={POSTGRES_STATEMENT_TIMEOUT_MS} -clock_timeout={POSTGRES_LOCK_TIMEOUT_MS}"
)
# Брошенная транзакция API не должна удерживать ресурсы неопределённо долго.
API_IDLE_TRANSACTION_TIMEOUT_MS = 10_000
LOCAL_COOKIE_PREFIX = "pf-local-"

STAGE_HTTP_PORT = 18443
STAGE_GATE = Path("/run/peakflow-gate")
STAGE_REPORT_DIRECTORY = Path("/app/.local/reports-stage")
STAGE_COOKIE_PREFIX = "__Host-pf-stage-"
PUBLIC_COOKIE_PREFIX = "__Host-pf-public-"
# Для серверных HTTPS-профилей допускаем только одно DNS-имя, без порта и пути.
HTTPS_HOST_MAX_LENGTH = 253
DNS_LABEL_MAX_LENGTH = 63
DNS_LABEL_SUFFIX = rf"(?:[a-z0-9-]{{0,{DNS_LABEL_MAX_LENGTH - 2}}}[a-z0-9])?"
HTTPS_HOST_PATTERN = re.compile(rf"(?:[a-z0-9]{DNS_LABEL_SUFFIX}\.)+[a-z]{DNS_LABEL_SUFFIX}")
# Имена БД и роли не секретны, их задаёт оператор. 63 байта — предел PostgreSQL.
POSTGRES_IDENTIFIER_MAX_LENGTH = 63
POSTGRES_IDENTIFIER = re.compile(rf"[a-z_][a-z0-9_]{{0,{POSTGRES_IDENTIFIER_MAX_LENGTH - 1}}}")
SMTP_USERNAME_NAME = "PEAKFLOW_SMTP_USERNAME"
SMTP_PASSWORD_NAME = "PEAKFLOW_SMTP_PASSWORD"
CAPTCHA_SITE_KEY_NAME = "PEAKFLOW_CAPTCHA_SITE_KEY"
CAPTCHA_SECRET_NAME = "PEAKFLOW_CAPTCHA_SECRET"
# Рабочий запас синтетического стенда. Порог для VPS подбирается по его замерам.
STAGE_MIN_FREE_BYTES = 512 * 1024**2

type Runtime = Literal["development", "test", "stage", "public"]
type SMTPMode = Literal["mailpit", "starttls", "tls"]
type CaptchaMode = Literal["local", "smartcaptcha"]


@dataclass(frozen=True)
class Settings:
    """Профиль с автономными умолчаниями и явно включаемыми внешними адаптерами."""

    runtime: Runtime
    stage_port: int = STAGE_HTTP_PORT
    test_web_port: int = LOCAL_WEB_PORT
    smtp_mode: SMTPMode = "mailpit"
    smtp_host: str = ""
    smtp_port: int = SMTP_STARTTLS_PORT
    smtp_sender: str = "peakflow@example.invalid"
    smtp_username: str = field(default="", repr=False)
    smtp_password: str = field(default="", repr=False)
    captcha_mode: CaptchaMode = "local"
    captcha_site_key: str = ""
    captcha_secret: str = field(default="", repr=False)
    captcha_hosts: tuple[str, ...] = ()
    local_review: bool = False
    stage_https_host: str | None = None
    registration_enabled: bool = False
    public_https_host: str = ""
    postgres_user: str = ""
    postgres_database: str = ""

    def __post_init__(self) -> None:
        """Проверить адреса, параметры профиля и полноту выбранных интеграций."""
        if self.runtime not in ("development", "test", "stage", PUBLIC_RUNTIME):
            raise ValueError("Stage 0 baseline and isolated stage profiles only")
        if self.stage_https_host is not None and (
            self.runtime != "stage" or not valid_https_host(self.stage_https_host)
        ):
            raise ValueError("Invalid stage HTTPS host")
        if self.runtime == PUBLIC_RUNTIME and (
            not valid_https_host(self.public_https_host)
            or not POSTGRES_IDENTIFIER.fullmatch(self.postgres_user)
            or not POSTGRES_IDENTIFIER.fullmatch(self.postgres_database)
        ):
            raise ValueError("Invalid public HTTPS host or PostgreSQL identifiers")
        if self.local_review and (self.runtime != "test" or self.test_web_port != REVIEW_WEB_PORT):
            raise ValueError("Local review requires test runtime and its fixed web port")
        if self.smtp_mode not in ("mailpit", "starttls", "tls"):
            raise ValueError("Invalid SMTP mode")
        if self.captcha_mode not in ("local", "smartcaptcha"):
            raise ValueError("Invalid captcha mode")
        if self.runtime == "test" and (self.smtp_mode != "mailpit" or self.captcha_mode != "local"):
            raise ValueError("Test profile must remain offline")
        if self.smtp_mode != "mailpit" and (
            not self.smtp_host
            or not self.smtp_username
            or not self.smtp_password
            or not 1 <= self.smtp_port <= 65535
            or "@" not in self.smtp_sender
            or any(c in self.smtp_sender for c in "\r\n")
        ):
            raise ValueError("Incomplete external SMTP configuration")
        if self.captcha_mode == "smartcaptcha" and (
            not self.captcha_site_key or not self.captcha_secret or not self.captcha_hosts
        ):
            raise ValueError("Incomplete SmartCaptcha configuration")

    @property
    def deployed(self) -> bool:
        """Определить профиль с HTTPS, барьерами и выделенными контейнерами."""
        return self.runtime in ("stage", PUBLIC_RUNTIME)

    @property
    def database_url(self) -> str:
        """Собрать адрес выделенной БД. Рабочий пароль берётся из postgres.env."""
        if self.runtime == PUBLIC_RUNTIME:
            password = runtime_hex(POSTGRES_FILE, POSTGRES_PASSWORD_NAME)
            return (
                f"postgresql+psycopg://{self.postgres_user}:{password}"
                f"@postgres/{self.postgres_database}"
            )
        if self.runtime == "stage":
            return "postgresql+psycopg://peakflow:synthetic-only@postgres:5432/peakflow_stage"
        if self.local_review:
            port, name = LOCAL_POSTGRES_PORT, REVIEW_DATABASE_NAME
        elif self.runtime == "test":
            port, name = TEST_POSTGRES_PORT, "peakflow_test"
        else:
            port, name = LOCAL_POSTGRES_PORT, "peakflow_dev"
        return f"postgresql+psycopg://peakflow:synthetic-only@127.0.0.1:{port}/{name}"

    @property
    def redis_url(self) -> str:
        """Разделить номера Redis для локальных профилей."""
        if self.deployed:
            return "redis://redis:6379/0"
        if self.local_review:
            return f"redis://127.0.0.1:56379/{REVIEW_REDIS_DATABASE}"
        return f"redis://127.0.0.1:56379/{1 if self.runtime == 'test' else 0}"

    @property
    def report_directory(self) -> Path:
        """Закрытый том относительно рабочего каталога роли; профили не смешиваются."""
        if self.deployed:
            return STAGE_REPORT_DIRECTORY
        if self.local_review:
            return Path.cwd() / ".local" / "reports-review"
        return Path.cwd() / ".local" / ("reports-" + self.runtime)

    @property
    def smtp_address(self) -> tuple[str, int]:
        """Выбрать Mailpit либо явно настроенный оператором защищённый SMTP."""
        if self.smtp_mode != "mailpit":
            return self.smtp_host, self.smtp_port
        if self.deployed:
            return "mailpit", 1025
        return LOCAL_HOST, TEST_SMTP_PORT if self.runtime == "test" else DEVELOPMENT_SMTP_PORT

    @property
    def origin(self) -> str:
        """Сопоставить запрос с единственным origin его профиля."""
        if self.runtime == PUBLIC_RUNTIME:
            return f"https://{self.public_https_host}"
        if self.runtime == "stage":
            host = self.stage_https_host or f"{LOCAL_HOST}:{self.stage_port}"
            return f"https://{host}"
        if self.runtime == "test":
            return f"http://{LOCAL_HOST}:{self.test_web_port}"
        return LOCAL_ORIGIN

    @property
    def cookie_prefix(self) -> str:
        """Отделить браузерные cookies стенда от локальной разработки."""
        if self.runtime == PUBLIC_RUNTIME:
            return PUBLIC_COOKIE_PREFIX
        if self.local_review:
            return REVIEW_COOKIE_PREFIX
        return STAGE_COOKIE_PREFIX if self.runtime == "stage" else LOCAL_COOKIE_PREFIX

    @property
    def gate_directory(self) -> Path | None:
        """Подключить барьер только к выделенному профилю выпуска."""
        return STAGE_GATE if self.deployed else None


def valid_https_host(host: str) -> bool:
    """Проверить каноническое DNS-имя для HTTPS."""
    return len(host) <= HTTPS_HOST_MAX_LENGTH and bool(HTTPS_HOST_PATTERN.fullmatch(host))


def with_integrations(settings: Settings) -> Settings:
    """Загрузить только явно включённые адаптеры; test не читает их параметры."""
    if settings.runtime == "test":
        return settings
    smtp_mode = environ.get("PEAKFLOW_SMTP_MODE", "mailpit")
    captcha_mode = environ.get("PEAKFLOW_CAPTCHA_MODE", "local")
    if smtp_mode not in ("mailpit", "starttls", "tls"):
        raise ValueError("Invalid SMTP mode")
    if captcha_mode not in ("local", "smartcaptcha"):
        raise ValueError("Invalid captcha mode")
    if smtp_mode != "mailpit":
        smtp = (
            read_runtime_env(POSTBOX_FILE, SMTP_USERNAME_NAME, SMTP_PASSWORD_NAME)
            if settings.runtime == PUBLIC_RUNTIME
            else environ
        )
        settings = replace(
            settings,
            smtp_mode=cast(SMTPMode, smtp_mode),
            smtp_host=environ.get("PEAKFLOW_SMTP_HOST", ""),
            smtp_port=int(
                environ.get(
                    "PEAKFLOW_SMTP_PORT",
                    str(SMTP_STARTTLS_PORT if smtp_mode == "starttls" else SMTP_TLS_PORT),
                )
            ),
            smtp_sender=environ.get("PEAKFLOW_SMTP_SENDER", ""),
            smtp_username=smtp.get(SMTP_USERNAME_NAME, ""),
            smtp_password=smtp.get(SMTP_PASSWORD_NAME, ""),
        )
    if captcha_mode == "smartcaptcha":
        captcha = (
            read_runtime_env(SMARTCAPTCHA_FILE, CAPTCHA_SITE_KEY_NAME, CAPTCHA_SECRET_NAME)
            if settings.runtime == PUBLIC_RUNTIME
            else environ
        )
        settings = replace(
            settings,
            captcha_mode=cast(CaptchaMode, captcha_mode),
            captcha_site_key=captcha.get(CAPTCHA_SITE_KEY_NAME, ""),
            captcha_secret=captcha.get(CAPTCHA_SECRET_NAME, ""),
            captcha_hosts=tuple(
                host.strip().lower()
                for host in environ.get("PEAKFLOW_CAPTCHA_HOSTS", "").split(",")
                if host.strip()
            ),
        )
    return settings


def load_public_settings(registration_enabled: bool) -> Settings:
    """Проверить реквизиты БД до запуска роли и загрузить выбранные интеграции."""
    settings = Settings(
        PUBLIC_RUNTIME,
        registration_enabled=registration_enabled,
        public_https_host=environ.get("PEAKFLOW_PUBLIC_HTTPS_HOST", ""),
        postgres_user=environ.get("PEAKFLOW_POSTGRES_USER", ""),
        postgres_database=environ.get("PEAKFLOW_POSTGRES_DB", ""),
    )
    runtime_hex(POSTGRES_FILE, POSTGRES_PASSWORD_NAME)
    return with_integrations(settings)


def load_settings() -> Settings:
    """Прочитать профиль/адаптеры без dotenv; test всегда автономен."""
    runtime = environ.get("PEAKFLOW_RUNTIME", "development")
    # Локальные сценарии доступны по умолчанию, а контур выпуска требует явного допуска.
    registration = environ.get(
        "PEAKFLOW_REGISTRATION_ENABLED", "1" if runtime in ("development", "test") else "0"
    )
    if registration not in ("0", "1"):
        raise ValueError("Invalid registration switch")
    registration_enabled = registration == "1"
    review = environ.get("PEAKFLOW_LOCAL_REVIEW", "0")
    if review not in ("0", "1") or (review == "1" and runtime != "test"):
        raise ValueError("Invalid local review selector")
    if runtime == "development":
        return Settings("development", registration_enabled=registration_enabled)
    if runtime == "test":
        port = int(
            environ.get(
                "PEAKFLOW_E2E_WEB_PORT", str(REVIEW_WEB_PORT if review == "1" else LOCAL_WEB_PORT)
            )
        )
        if not 1024 <= port <= 65535:
            raise ValueError("Invalid test web port")
        return Settings(
            "test",
            test_web_port=port,
            local_review=review == "1",
            registration_enabled=registration_enabled,
        )
    if runtime == "stage":
        port = int(environ.get("PEAKFLOW_STAGE_PORT", str(STAGE_HTTP_PORT)))
        if not 1024 <= port <= 65535:
            raise ValueError("Invalid stage HTTPS port")
        return with_integrations(
            Settings(
                "stage",
                port,
                stage_https_host=environ.get("PEAKFLOW_STAGE_HTTPS_HOST"),
                registration_enabled=registration_enabled,
            )
        )
    if runtime == PUBLIC_RUNTIME:
        return load_public_settings(registration_enabled)
    raise ValueError("Stage 0 baseline and isolated stage profiles only")
