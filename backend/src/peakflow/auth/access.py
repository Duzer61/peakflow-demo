"""Публичный доступ: блокирующие изменения и проверка в read-only снимке."""

import hmac
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import RowMapping

from peakflow.accounts.roles import AdminRole, active_role
from peakflow.auth.context import Context
from peakflow.auth.limits import SESSION_IDLE_TTL
from peakflow.db.queries import Queries
from peakflow.errors import Rejected
from peakflow.operations.models import OperationContext
from peakflow.security.primitives import digest, mac


@dataclass(frozen=True)
class Access:
    """Проверенные ID и ревизии одного снимка/транзакции без cookie и account-row."""

    account_id: UUID
    browser_id: UUID
    session_id: UUID
    security_revision: int
    measurements_revision: int
    comparison_revision: int
    now: datetime
    report_quota_exempt: bool = False
    admin_role: AdminRole | None = None

    def operations(self) -> OperationContext:
        """Сузить права до минимальных данных admission/receipt."""
        return OperationContext(self.browser_id, self.account_id, self.security_revision, self.now)


def from_row(row: RowMapping, now: datetime) -> Access:
    """Материализовать только проверенные поля того же read-only снимка."""
    return Access(
        row["id"],
        row["browser_id"],
        row["session_id"],
        row["security_revision"],
        row["measurements_revision"],
        row["comparison_revision"],
        now,
        admin_role=active_role(row["role"], row["role_revision"], row["admin_role_revision"]),
    )


def operation_context(ctx: Context) -> OperationContext:
    """Зафиксировать текущие права на нужном шаге auth, включая анонимный browser."""
    ctx.require_browser()
    assert ctx.browser is not None
    return OperationContext(
        ctx.browser["id"],
        ctx.account["id"] if ctx.account else None,
        ctx.account["security_revision"] if ctx.account else None,
        ctx.now,
    )


def locked_access(
    repo: Queries,
    cookies: dict[str, str],
    csrf: str,
    now: datetime,
    clock: Callable[[], datetime] | None,
) -> Access:
    """Взять browser→account→session locks и проверить свежие сроки/CSRF без commit."""
    ctx = Context(repo, cookies, now)
    ctx.retime(clock() if clock else now)
    ctx.require_browser()
    ctx.require_account()
    assert ctx.account is not None and ctx.browser is not None and ctx.session is not None
    if not hmac.compare_digest(ctx.csrf(), csrf):
        raise Rejected("csrf_failed")
    return Access(
        ctx.account["id"],
        ctx.browser["id"],
        ctx.session["id"],
        ctx.account["security_revision"],
        ctx.account["measurements_revision"],
        ctx.account["comparison_revision"],
        ctx.now,
        ctx.account["report_quota_exempt"],
        ctx.admin_role(),
    )


def read_access(
    repo: Queries, cookies: dict[str, str], csrf: str, now: datetime, mutating_transport: bool
) -> Access:
    """
    Проверить browser/session в Session текущего read-only RR без locks/продления idle.

    Вызывающий сценарий уже открыл снимок; здесь нет новой Session или commit.
    Доступ и последующие данные/ревизии поэтому относятся к одному состоянию БД.
    """
    row = repo.one(
        "SELECT a.id,a.measurements_revision,a.comparison_revision,a.security_revision, "
        "b.id AS browser_id,s.id AS session_id,a.role,a.role_revision,s.admin_role_revision "
        "FROM accounts a "
        "JOIN sessions s ON s.account_id=a.id JOIN browser_contexts b ON b.id=s.browser_id "
        "WHERE s.token_hash=:session AND b.token_hash=:browser AND b.expires_at>:now "
        "AND a.deleted_at IS NULL AND s.revoked_at IS NULL AND s.absolute_expires_at>:now "
        "AND s.last_activity_at>:idle AND s.security_revision=a.security_revision",
        session=digest(cookies.get("session", "")),
        browser=digest(cookies.get("browser", "")),
        now=now,
        idle=now - SESSION_IDLE_TTL,
    )
    if row is None:
        raise Rejected("authentication_required")
    if mutating_transport and not hmac.compare_digest(
        mac("csrf", cookies.get("browser", "")).hex(), csrf
    ):
        raise Rejected("csrf_failed")
    return from_row(row, now)
