"""Контракт регистрации, независимость приложений и граница HTTP без SQL."""

import logging
from datetime import datetime
from pathlib import Path
from typing import Any, get_type_hints

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine
from starlette.responses import Response

from peakflow.admin.service import AdminService
from peakflow.api.bootstrap import install, register_routes
from peakflow.app import create_app
from peakflow.auth.service import AuthService
from peakflow.contract.endpoints import ENDPOINTS, Endpoint
from peakflow.contract.runtime import RUNTIME_ENDPOINTS
from peakflow.diary.service import ACTIONS as DIARY_ACTIONS
from peakflow.diary.service import DiaryService
from peakflow.operations.entrypoints import OperationService
from peakflow.reports.http import ReportHTTP
from peakflow.reports.service import ReportService
from peakflow.reports.storage import Storage

ID = "00000000-0000-4000-8000-000000000001"
EXPIRY = "2026-10-30T12:00:00Z"
ADMIN_DRAFT = {"subject": "Synthetic", "body": "Synthetic body", "target_id": None}
ADMIN_TARGET = {"email": "test@example.invalid", "current_password": "Synthetic phrase 2026"}


@pytest.mark.parametrize(("setting", "enabled"), [(None, False), ("0", False), ("1", True)])
def test_registration_http_uses_stage_setting(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, setting: str | None, enabled: bool
) -> None:
    """Публичный флаг доступен без сессии; закрытый старт не обращается к БД."""
    monkeypatch.setenv("PEAKFLOW_RUNTIME", "stage")
    monkeypatch.setenv("PEAKFLOW_STAGE_HTTPS_HOST", "launch.example.invalid")
    monkeypatch.setenv("PEAKFLOW_SMTP_MODE", "mailpit")
    monkeypatch.setenv("PEAKFLOW_CAPTCHA_MODE", "local")
    monkeypatch.setattr("peakflow.api.bootstrap.configure_stage_events", lambda _role: None)
    monkeypatch.setattr("peakflow.config.STAGE_GATE", None)
    if setting is None:
        monkeypatch.delenv("PEAKFLOW_REGISTRATION_ENABLED", raising=False)
    else:
        monkeypatch.setenv("PEAKFLOW_REGISTRATION_ENABLED", setting)
    origin = "https://launch.example.invalid"
    engine = create_engine("postgresql+psycopg://127.0.0.1:1/unused")
    app = create_app(engine=engine, report_storage=Storage(tmp_path))
    with TestClient(app, base_url=origin) as client:
        response = client.get("/api/v1/auth/registration/config")
        assert response.status_code == 200
        assert response.json() == {"registration_enabled": enabled}
        assert response.headers["cache-control"] == "no-store"
        assert "set-cookie" not in response.headers
        if not enabled:
            response = client.post(
                "/api/v1/auth/registration",
                headers={"Origin": origin},
                json={
                    "email": "new@example.invalid",
                    "password": "Synthetic phrase 2026",
                    "name": None,
                    "tab_id": ID,
                    "captcha": {"token": "local-success"},
                    "operation": operation_permit(),
                },
            )
            assert response.status_code == 403
            assert response.json()["code"] == "registration_closed"
    engine.dispose()


def admin_samples() -> dict[str, Any]:
    """Выходы всех административных маршрутов без SQL и почты."""
    entry = {
        "id": ID,
        "occurred_at": EXPIRY,
        "kind": "broadcast",
        "source": "admin",
        "actor_id": ID,
        "target_id": None,
        "old_role": None,
        "new_role": None,
        "pdf_exempt": None,
        "mail": {"total": 1, "pending": 1, "accepted": 0, "failed": 0, "unknown": 0, "skipped": 0},
    }
    return {
        "AdminOverview": {
            "total": 1,
            "registrations": 1,
            "active_users": 0,
            "logins": 1,
            "captcha_successful": 0,
            "tracking_started_at": EXPIRY,
            "broadcast": entry,
        },
        "AdminUsers": {"users": [], "has_next": False},
        "AdminUserCard": {
            "id": ID,
            "email": ADMIN_TARGET["email"],
            "email_verified": True,
            "created_at": EXPIRY,
            "last_login_at": None,
            "activity_at": None,
            "measurements": 0,
            "measurements_added": 0,
            "measurements_updated": 0,
            "measurements_deleted": 0,
            "reports_ready": 0,
            "role": "user",
            "report_quota_exempt": False,
            "last_mail": None,
        },
        "AdminChanged": {"applied": True},
        "AdminJournal": {"entries": [entry], "has_next": False},
        "AdminJournalEntry": entry,
        "AdminMailPreview": {
            "operation_id": ID,
            "token": "synthetic",
            "count": 1,
            "email": None,
            "subject": ADMIN_DRAFT["subject"],
            "body": ADMIN_DRAFT["body"],
        },
        "AdminMailConfirmation": {"operation": entry},
    }


def operation_permit() -> dict[str, str]:
    return {"operation_id": ID, "permit": "synthetic", "expires_at": EXPIRY}


def diary_samples() -> dict[str, Any]:
    """Полные синтетические DTO для проверки транспорта без SQL."""
    settings: dict[str, Any] = {
        "birth_date": None,
        "sex": None,
        "height": None,
        "personal_pef": None,
        "mode": "none",
    }
    measurement = {
        "date": "2026-10-29",
        "period": "am",
        "pef": 480,
        "comment": "",
        "symptoms": {
            "cough": False,
            "breathlessness": False,
            "wheezing": False,
            "chest_tightness": False,
        },
    }
    comparison = {
        "basis": None,
        "percent": None,
        "percent_display": None,
        "zone": None,
        "unavailable": "not_configured",
        "method_version": None,
    }
    context = {
        "range": {"start": "2026-10-29", "end": "2026-10-29", "timezone": "UTC"},
        "measurements_revision": 0,
        "comparison_revision": 0,
        "calculation_version": "synthetic",
        "basis_id": "synthetic-basis",
    }
    local = {"server_time": EXPIRY, "today": "2026-10-29", "timezone": "UTC"}
    history: dict[str, Any] = {"context": context, "days": [], "next_cursor": None}
    statistics = {
        "measurement_count": 0,
        "expected_slots": 2,
        "complete_days": 0,
        "average_pef": None,
        "maximum_pef": None,
        "coverage_percent": 0,
        "average_am": None,
        "average_pm": None,
        "red_count": 0,
        "yellow_count": 0,
        "green_count": 0,
        "without_comparison_count": 0,
    }
    return {
        "ComparisonSettings": settings,
        "MeasurementInput": {**measurement, "timezone": "UTC"},
        "HistoryEntry": {
            "measurement": {**measurement, "id": ID, "revision": 1},
            "comparison": comparison,
            "basis_id": "synthetic-basis",
        },
        "ComparisonState": {
            "revision": 0,
            "settings": settings,
            "comparison": comparison,
            "last_personal_pef": None,
        },
        "ComparisonPreview": {
            "expected_revision": 0,
            "confirmation": "synthetic",
            "previous": comparison,
            "proposed": comparison,
        },
        "Today": {"local": local, "basis_id": "synthetic-basis", "am": None, "pm": None},
        "HistoryPage": history,
        "Overview": {
            "local": local,
            "context": context,
            "detail": "periods",
            "points": [],
            "zone_bands": [],
            "has_earlier_measurements": False,
            "comparison": comparison,
            "statistics": statistics,
            "history": history,
        },
    }


def request_body(endpoint: Endpoint) -> dict[str, Any] | None:
    if endpoint.request is None:
        return None
    additions: dict[str, dict[str, Any]] = {
        "OperationPermitRequest": {
            "kind": "measurement_create",
            "target_id": None,
            "expected_account_id": ID,
        },
        "Mutation": {},
        "Login": {
            "email": "test@example.invalid",
            "password": "Synthetic phrase 2026",
            "captcha": {"token": "local-success"},
        },
        "RegisterStart": {
            "email": "test@example.invalid",
            "password": "Synthetic phrase 2026",
            "name": None,
            "tab_id": ID,
            "confirmation": {
                "terms_accepted": True,
                "data_consent_given": True,
                "terms_version": "synthetic-terms",
                "privacy_version": "synthetic-privacy",
                "consent_version": "synthetic-consent",
            },
            "captcha": {"token": "local-success"},
        },
        "RecoveryStart": {
            "email": "test@example.invalid",
            "tab_id": ID,
            "captcha": {"token": "local-success"},
        },
        "EmailChangeStart": {
            "new_email": "new@example.invalid",
            "tab_id": ID,
            "current_password": "Synthetic phrase 2026",
            "captcha": {"token": "local-success"},
        },
        "RegisterAddressChange": {
            "email": "new@example.invalid",
            "captcha": {"token": "local-success"},
        },
        "FlowResend": {"recipient": "primary", "captcha": {"token": "local-success"}},
        "FlowVerify": {"recipient": "primary", "code": "012345"},
        "RecoveryComplete": {"new_password": "Synthetic phrase 2026"},
        "ProfileUpdate": {"name": None, "expected_revision": 1},
        "AccountDelete": {"current_password": "Synthetic current password 2026"},
        "PasswordChange": {
            "current_password": "Synthetic phrase 2026",
            "new_password": "New synthetic phrase 2026",
        },
    }
    samples = diary_samples()
    additions.update(
        {
            "TodayRequest": {"timezone": "UTC"},
            "ComparisonPreviewRequest": {
                "expected_revision": 0,
                "settings": samples["ComparisonSettings"],
                "timezone": "UTC",
            },
            "AdminPage": {"page": 1},
            "AdminUsersQuery": {
                "period_days": 7,
                "page": 1,
                "search": "",
                "sort": "created_at",
                "direction": "desc",
                "quota_exempt_only": False,
            },
            "AdminRoleChange": {**ADMIN_TARGET, "role": "admin"},
            "AdminQuotaChange": {"email": ADMIN_TARGET["email"], "enabled": True},
            "AdminDelete": {**ADMIN_TARGET, "confirmed": True},
            "AdminMailDraft": ADMIN_DRAFT,
            "AdminMailConfirm": {
                **ADMIN_DRAFT,
                "token": "synthetic",
                "phrase": None,
                "current_password": None,
            },
            "ComparisonApply": {
                "expected_revision": 0,
                "settings": samples["ComparisonSettings"],
                "timezone": "UTC",
                "confirmation": "synthetic",
            },
            "MeasurementCreate": {"measurement": samples["MeasurementInput"]},
            "MeasurementUpdate": {
                "measurement": samples["MeasurementInput"],
                "expected_revision": 1,
            },
            "RevisionMutation": {"expected_revision": 1},
            "OverviewRequest": {
                "start": "2026-10-29",
                "end": "2026-10-29",
                "timezone": "UTC",
                "detail": "auto",
            },
            "HistoryRequest": {"cursor": "synthetic"},
            "ReportRequest": {
                "range": {"start": "2026-10-23", "end": "2026-10-29", "timezone": "UTC"},
                "language": "ru",
                "name": None,
                "detail": "periods",
                "include_comments": True,
                "appearance": "lines",
            },
        }
    )
    fields = additions[endpoint.request.__name__]
    return (
        fields
        if endpoint.name.startswith("admin")
        or endpoint.name in {"permit", "today", "overview", "history", "comparisonPreview"}
        else {"operation": operation_permit(), **fields}
    )


class ServiceProbe:
    """Запомнить engine фактически вызванного сервиса без открытия соединений."""

    def __init__(self) -> None:
        self.response_cookies: dict[str, str] = {}
        self.calls: list[tuple[Engine, str, dict[str, Any], str | None]] = []

    def handle(
        self,
        service: AuthService | DiaryService | OperationService | ReportService | AdminService,
        action: str,
        data: dict[str, Any],
        target: str | None,
        cookies: dict[str, str],
        csrf: str,
        origin: str | None,
        ip: str,
        now: datetime,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        if action in DIARY_ACTIONS:
            assert isinstance(service, DiaryService)
        elif action in {"permit", "operation"}:
            assert isinstance(service, OperationService)
        elif action.startswith("admin"):
            assert isinstance(service, AdminService)
        elif action.startswith("report"):
            assert isinstance(service, ReportService)
        else:
            assert isinstance(service, AuthService)
        self.calls.append((service.engine, action, data, target))
        endpoint = next(item for item in ENDPOINTS if item.name == action)
        assert endpoint.response is not None
        responses: dict[str, dict[str, Any]] = {
            "CaptchaConfig": {"mode": "local", "site_key": None},
            "RegistrationConfig": {"registration_enabled": False},
            "SessionState": {"authenticated": False, "profile": None, "csrf_token": "synthetic"},
            "Profile": {"id": ID, "revision": 1, "email": "test@example.invalid", "name": None},
            "OperationPermit": operation_permit(),
            "OperationResult": {
                "operation_id": ID,
                "state": "committed",
                "resource_id": None,
                "resource_revision": None,
                "measurements_revision": None,
                "comparison_revision": None,
            },
            "FlowState": {
                "id": ID,
                "purpose": "registration",
                "step": "code",
                "email": None,
                "new_email": None,
                "old_confirmed": False,
                "new_confirmed": False,
                "expires_at": EXPIRY,
                "codes": {"primary": None, "old": None, "new": None},
                "grant_expires_at": None,
            },
        }
        report = {
            "id": ID,
            "state": "queued",
            "accepted_at": EXPIRY,
            "ready_at": None,
            "available_until": None,
            "downloaded": False,
            "error_code": None,
        }
        responses["ReportStatus"] = report
        responses["ReportCurrent"] = {**report, "available": []}
        responses.update(diary_samples())
        responses.update(admin_samples())
        return responses[endpoint.response.__name__], self.response_cookies


# Подмена на уровне класса сохраняет обычное связывание self у AuthService.handle.
def record_handle(
    service: AuthService | DiaryService | OperationService | ReportService | AdminService,
    probe: ServiceProbe,
    action: str,
    data: dict[str, Any],
    target: str | None,
    cookies: dict[str, str],
    csrf: str,
    origin: str | None,
    ip: str,
    now: datetime,
) -> tuple[dict[str, Any], dict[str, str]]:
    return probe.handle(service, action, data, target, cookies, csrf, origin, ip, now)


def test_runtime_routes_use_explicit_contract_dto() -> None:
    app = create_app()
    routes = {
        (route.path, method): route
        for route in app.routes
        if isinstance(route, APIRoute)
        for method in route.methods or set()
    }
    expected = [endpoint for endpoint in ENDPOINTS if endpoint.name in RUNTIME_ENDPOINTS]
    assert set(routes) == {
        ("/healthz", "GET"),
        *(("/api/v1" + endpoint.path, endpoint.method.upper()) for endpoint in expected),
    }
    for endpoint in expected:
        route = routes[("/api/v1" + endpoint.path, endpoint.method.upper())]
        assert route.methods == {endpoint.method.upper()}
        assert get_type_hints(route.endpoint).get("body") is endpoint.request


def test_apps_keep_their_engine_hosts_and_single_logging_handler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from functools import partialmethod

    from fastapi import FastAPI

    probe = ServiceProbe()
    monkeypatch.setattr(AuthService, "handle", partialmethod(record_handle, probe))
    monkeypatch.setattr(DiaryService, "handle", partialmethod(record_handle, probe))
    monkeypatch.setattr(OperationService, "handle", partialmethod(record_handle, probe))
    monkeypatch.setattr(ReportService, "handle", partialmethod(record_handle, probe))
    monkeypatch.setattr(AdminService, "handle", partialmethod(record_handle, probe))
    monkeypatch.setattr(ReportHTTP, "response", partialmethod(record_file, probe))
    first_engine = create_engine("sqlite://")
    second_engine = create_engine("sqlite://")
    first, second = FastAPI(), FastAPI()
    logger = logging.getLogger("peakflow.events")
    install(first, first_engine)
    handlers = tuple(logger.handlers)
    install(second, second_engine, test_runtime=True)
    assert tuple(logger.handlers) == handlers
    with (
        TestClient(first, base_url="http://127.0.0.1:8001") as a,
        TestClient(second, base_url="http://127.0.0.1:8001") as b,
    ):
        assert a.get("/api/v1/session").status_code == 403
        assert b.get("/api/v1/session").status_code == 200
        assert a.get("http://127.0.0.1:8000/api/v1/session").status_code == 200
        for client, base in [(a, "http://127.0.0.1:8000"), (b, "http://127.0.0.1:8001")]:
            headers = {"Origin": "http://127.0.0.1:5173"}
            assert (
                client.post(
                    base + "/api/v1/operations/permits",
                    json={"kind": "login", "target_id": None},
                    headers=headers,
                ).status_code
                == 200
            )
            assert (
                client.post(
                    base + "/api/v1/diary/today",
                    json={"timezone": "UTC"},
                    headers=headers,
                ).status_code
                == 200
            )
    login_permit_body = {"kind": "login", "target_id": None, "expected_account_id": None}
    assert probe.calls == [
        (second_engine, "session", {}, None),
        (first_engine, "session", {}, None),
        (first_engine, "permit", login_permit_body, None),
        (first_engine, "today", {"timezone": "UTC"}, None),
        (second_engine, "permit", login_permit_body, None),
        (second_engine, "today", {"timezone": "UTC"}, None),
    ]
    first_engine.dispose()
    second_engine.dispose()


@pytest.mark.parametrize(
    "endpoint",
    [item for item in ENDPOINTS if item.name in RUNTIME_ENDPOINTS],
    ids=lambda item: item.name,
)
def test_http_dispatches_each_runtime_method_with_its_validated_payload(
    endpoint: Endpoint,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from functools import partialmethod

    probe = ServiceProbe()
    monkeypatch.setattr(AuthService, "handle", partialmethod(record_handle, probe))
    monkeypatch.setattr(DiaryService, "handle", partialmethod(record_handle, probe))
    monkeypatch.setattr(OperationService, "handle", partialmethod(record_handle, probe))
    monkeypatch.setattr(ReportService, "handle", partialmethod(record_handle, probe))
    monkeypatch.setattr(AdminService, "handle", partialmethod(record_handle, probe))
    monkeypatch.setattr(ReportHTTP, "response", partialmethod(record_file, probe))
    engine = create_engine("sqlite://")
    body = request_body(endpoint)
    path = (
        endpoint.path.replace("{operation_id}", ID)
        .replace("{flow_id}", ID)
        .replace("{measurement_id}", ID)
        .replace("{report_id}", ID)
        .replace("{account_id}", ID)
    )
    with TestClient(create_app(engine=engine), base_url="http://127.0.0.1:5173") as client:
        response = client.request(
            endpoint.method,
            "/api/v1" + path,
            json=body,
            headers={"Origin": "http://127.0.0.1:5173"},
        )
    assert response.status_code == endpoint.status
    expected_target = ID if "{" in endpoint.path else None
    transported = body or {}
    if endpoint.name in {"comparison", "measurement"}:
        transported = {"timezone": "UTC"}
    if endpoint.name in {"adminOverview", "adminUser"}:
        transported = {"period_days": 7}
    assert probe.calls == [(engine, endpoint.name, transported, expected_target)]
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Vary"] == "Cookie"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert (
        response.headers["Content-Security-Policy"] == "default-src 'none'; frame-ancestors 'none'"
    )
    from uuid import UUID

    UUID(response.headers["X-Request-ID"])
    engine.dispose()


@pytest.mark.parametrize("groups", [[], [{"session": lambda: None}, {"session": lambda: None}]])
def test_registration_rejects_missing_or_duplicate_handlers(groups: Any) -> None:
    from fastapi import FastAPI

    app = FastAPI()
    with pytest.raises(ValueError, match="Runtime handlers|Duplicate runtime"):
        register_routes(app, groups)
    assert not any(isinstance(route, APIRoute) for route in app.routes)


def test_transport_preserves_set_and_delete_cookie_attributes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from functools import partialmethod

    probe = ServiceProbe()
    probe.response_cookies = {"browser": "synthetic-browser", "session": "synthetic-session"}
    monkeypatch.setattr(AuthService, "handle", partialmethod(record_handle, probe))
    with TestClient(create_app(), base_url="http://127.0.0.1:5173") as client:
        result = client.get("/api/v1/session")
        assert result.headers.get_list("set-cookie") == [
            "pf-local-browser=synthetic-browser; HttpOnly; Max-Age=7776000; Path=/; SameSite=lax",
            "pf-local-session=synthetic-session; HttpOnly; Max-Age=7776000; Path=/; SameSite=lax",
        ]
        probe.response_cookies = {"session": ""}
        removed = client.get("/api/v1/session").headers.get_list("set-cookie")
        assert len(removed) == 1
        assert removed[0].startswith('pf-local-session=""; expires=')
        assert removed[0].endswith("; HttpOnly; Max-Age=0; Path=/; SameSite=lax")


def record_file(
    adapter: ReportHTTP, probe: ServiceProbe, request: Any, identity: Any, head: bool
) -> Response:
    probe.calls.append(
        (adapter.service.engine, "reportFileHead" if head else "reportFile", {}, str(identity))
    )
    return Response(content=b"" if head else b"%PDF-synthetic", media_type="application/pdf")


def test_stage_registration_uses_configured_https_boundary(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from fastapi import FastAPI

    origin = "https://probe.example.invalid"
    monkeypatch.setenv("PEAKFLOW_RUNTIME", "stage")
    monkeypatch.setenv("PEAKFLOW_STAGE_HTTPS_HOST", "probe.example.invalid")
    monkeypatch.setattr("peakflow.api.bootstrap.configure_stage_events", lambda _role: None)
    app = FastAPI()
    install(app, create_engine("sqlite://"), report_storage=Storage(tmp_path))

    path = "/api/v1/auth/registration"
    with TestClient(app, base_url=origin) as client:
        assert client.post(path, json={}, headers={"Origin": origin}).status_code == 422
        assert (
            client.post(
                path, json={}, headers={"Origin": "http://probe.example.invalid"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                path, json={}, headers={"Host": "127.0.0.1:18443", "Origin": origin}
            ).status_code
            == 403
        )


def test_validation_reports_nested_pdf_field_without_echoing_input() -> None:
    body = {
        "range": {"start": "synthetic-invalid", "end": "2026-10-30", "timezone": "UTC"},
        "language": "ru",
        "name": None,
        "detail": "days",
        "include_comments": "synthetic-invalid",
        "operation": operation_permit(),
    }
    with TestClient(
        create_app(engine=create_engine("sqlite://")), base_url="http://127.0.0.1:8000"
    ) as client:
        result = client.post(
            "/api/v1/reports", json=body, headers={"Origin": "http://127.0.0.1:5173"}
        )
    assert result.status_code == 422
    assert {error["field"] for error in result.json()["errors"]} == {
        "range.start",
        "include_comments",
    }
    assert "synthetic-invalid" not in result.text
