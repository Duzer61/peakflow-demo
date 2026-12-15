"""Общая карта методов и DTO для HTTP-регистрации и изолированного экспорта."""

from dataclasses import dataclass

from pydantic import BaseModel

from peakflow.contract import admin as a
from peakflow.contract import models as m

# Префикс версии общий для фактической регистрации и публикуемой схемы.
API_PREFIX = "/api/v1"


@dataclass(frozen=True)
class Endpoint:
    """Метаданные API; runtime подключает только имена из RUNTIME_ENDPOINTS."""

    method: str
    path: str
    name: str
    request: type[BaseModel] | None
    response: type[BaseModel] | None
    access: str = "session"
    status: int = 200


ENDPOINTS = (
    Endpoint("get", "/admin/overview", "adminOverview", None, a.AdminOverview, "admin"),
    Endpoint("post", "/admin/users", "adminUsers", a.AdminUsersQuery, a.AdminUsers, "admin"),
    Endpoint("get", "/admin/users/{account_id}", "adminUser", None, a.AdminUserCard, "admin"),
    Endpoint("post", "/admin/journal", "adminJournal", a.AdminPage, a.AdminJournal, "admin"),
    Endpoint(
        "put",
        "/admin/users/{account_id}/role",
        "adminRole",
        a.AdminRoleChange,
        a.AdminChanged,
        "owner",
    ),
    Endpoint(
        "put",
        "/admin/users/{account_id}/pdf-quota",
        "adminQuota",
        a.AdminQuotaChange,
        a.AdminChanged,
        "admin",
    ),
    Endpoint(
        "delete", "/admin/users/{account_id}", "adminDelete", a.AdminDelete, a.AdminChanged, "admin"
    ),
    Endpoint(
        "get", "/admin/mail/{operation_id}", "adminMailResult", None, a.AdminJournalEntry, "admin"
    ),
    Endpoint(
        "post",
        "/admin/mail/preview",
        "adminMailPreview",
        a.AdminMailDraft,
        a.AdminMailPreview,
        "admin",
    ),
    Endpoint(
        "post",
        "/admin/mail/confirm",
        "adminMailConfirm",
        a.AdminMailConfirm,
        a.AdminMailConfirmation,
        "admin",
    ),
    Endpoint("get", "/session", "session", None, m.SessionState, "browser"),
    Endpoint("get", "/auth/captcha", "captchaConfig", None, m.CaptchaConfig, "browser"),
    Endpoint(
        "get",
        "/auth/registration/config",
        "registrationConfig",
        None,
        m.RegistrationConfig,
        "public",
    ),
    Endpoint("post", "/session/activity", "activity", m.Mutation, m.SessionState),
    Endpoint(
        "post",
        "/operations/permits",
        "permit",
        m.OperationPermitRequest,
        m.OperationPermit,
        "browser",
    ),
    Endpoint("get", "/operations/{operation_id}", "operation", None, m.OperationResult, "browser"),
    Endpoint("post", "/auth/login", "login", m.Login, m.SessionState, "browser"),
    Endpoint("post", "/auth/logout", "logout", m.Mutation, m.OperationResult),
    Endpoint(
        "post", "/auth/registration", "registration", m.RegisterStart, m.FlowState, "browser", 202
    ),
    Endpoint("post", "/auth/recovery", "recovery", m.RecoveryStart, m.FlowState, "browser", 202),
    Endpoint(
        "post", "/auth/email-change", "emailChange", m.EmailChangeStart, m.FlowState, "session", 202
    ),
    Endpoint(
        "post",
        "/auth/flows/{flow_id}/address",
        "registrationAddress",
        m.RegisterAddressChange,
        m.FlowState,
        "flow",
        202,
    ),
    Endpoint("get", "/auth/flows/{flow_id}", "flow", None, m.FlowState, "flow"),
    Endpoint(
        "post", "/auth/flows/{flow_id}/resend", "resend", m.FlowResend, m.FlowState, "flow", 202
    ),
    Endpoint("post", "/auth/flows/{flow_id}/verify", "verify", m.FlowVerify, m.FlowState, "flow"),
    Endpoint(
        "post",
        "/auth/flows/{flow_id}/password",
        "recoveryComplete",
        m.RecoveryComplete,
        m.SessionState,
        "flow",
    ),
    Endpoint("post", "/auth/flows/{flow_id}/cancel", "flowCancel", m.Mutation, m.FlowState, "flow"),
    Endpoint("post", "/diary/today", "today", m.TodayRequest, m.Today),
    Endpoint("get", "/account", "account", None, m.Profile),
    Endpoint("patch", "/account", "profileUpdate", m.ProfileUpdate, m.OperationResult),
    Endpoint("post", "/account/password", "passwordChange", m.PasswordChange, m.OperationResult),
    Endpoint("delete", "/account", "accountDelete", m.AccountDelete, m.OperationResult),
    Endpoint("get", "/comparison", "comparison", None, m.ComparisonState),
    Endpoint(
        "post",
        "/comparison/preview",
        "comparisonPreview",
        m.ComparisonPreviewRequest,
        m.ComparisonPreview,
    ),
    Endpoint("put", "/comparison", "comparisonApply", m.ComparisonApply, m.OperationResult),
    Endpoint(
        "post",
        "/measurements",
        "measurementCreate",
        m.MeasurementCreate,
        m.OperationResult,
        "session",
        201,
    ),
    Endpoint("get", "/measurements/{measurement_id}", "measurement", None, m.HistoryEntry),
    Endpoint(
        "put",
        "/measurements/{measurement_id}",
        "measurementUpdate",
        m.MeasurementUpdate,
        m.OperationResult,
    ),
    Endpoint(
        "delete",
        "/measurements/{measurement_id}",
        "measurementDelete",
        m.RevisionMutation,
        m.OperationResult,
    ),
    Endpoint("post", "/diary/overview", "overview", m.OverviewRequest, m.Overview),
    Endpoint("post", "/diary/history", "history", m.HistoryRequest, m.HistoryPage),
    Endpoint("post", "/reports", "reportCreate", m.ReportRequest, m.ReportStatus, "session", 202),
    Endpoint("get", "/reports/current", "reportCurrent", None, m.ReportCurrent),
    Endpoint("get", "/reports/{report_id}", "report", None, m.ReportStatus),
    Endpoint("post", "/reports/{report_id}/downloaded", "reportDownloaded", None, m.ReportStatus),
    Endpoint("get", "/reports/{report_id}/file", "reportFile", None, None),
    Endpoint("head", "/reports/{report_id}/file", "reportFileHead", None, None),
)
