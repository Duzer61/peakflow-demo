"""Административные сценарии и их границы транзакций."""

from collections.abc import Callable
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, RowMapping, text
from sqlalchemy.orm import Session

from peakflow.accounts.deletion import delete
from peakflow.accounts.report_permission import write_report_quota_exempt
from peakflow.admin import mail, read
from peakflow.admin.access import (
    RequestAccess,
    locked_context,
    require_current_proof,
    require_role,
    verify_password,
)
from peakflow.admin.journal import record
from peakflow.admin.owner import write_role
from peakflow.auth.access import read_access
from peakflow.auth.email import display_email
from peakflow.contract import admin as dto
from peakflow.db.queries import SERVICE_CONTROL_ID, Queries
from peakflow.errors import Rejected

type UserChange = dto.AdminRoleChange | dto.AdminQuotaChange | dto.AdminDelete
USER_WRITES: dict[str, type[UserChange]] = {
    "adminRole": dto.AdminRoleChange,
    "adminQuota": dto.AdminQuotaChange,
    "adminDelete": dto.AdminDelete,
}


def target_account(q: Queries, identity: UUID, email: str) -> RowMapping:
    """После account lock сверить живую цель и точный адрес из подтверждения."""
    target = q.one(
        "SELECT id,email,role FROM accounts WHERE id=:id AND deleted_at IS NULL",
        id=identity,
    )
    # Карточка может показывать Unicode-домен; сверяем точное показанное
    # представление либо прежний технический адрес, не меняя local-part/регистр.
    if not target or email not in {target["email"], display_email(target["email"])}:
        raise Rejected("admin_target_changed")
    return target


def mutate_user(
    q: Queries, change: UserChange, actor: UUID, now: datetime, target: RowMapping
) -> dict[str, bool]:
    """Выполнить одно изменение уже заблокированной и повторно сверенной цели."""
    identity: UUID = target["id"]
    if isinstance(change, dto.AdminRoleChange):
        previous = "user" if change.role == "admin" else "admin"
        if target["role"] != previous:
            raise Rejected("admin_target_protected")
        write_role(q, target, change.role, now, actor)
    elif isinstance(change, dto.AdminQuotaChange):
        write_report_quota_exempt(q, identity, change.enabled, now, actor)
    else:
        delete(q, identity, now)
        record(q, now, "deletion", actor=actor, target=identity)
        mail.deletion_notice(q, actor, now, target)
    return {"applied": True}


class AdminService:
    """Координировать чтения, подтверждения и записи, не храня данные запросов."""

    def __init__(self, engine: Engine, clock: Callable[[], datetime]) -> None:
        """Сохранить движок и серверные часы без SQL."""
        self.engine, self.clock = engine, clock

    def handle(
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
        """Обработать только зарегистрированное административное действие."""
        request = RequestAccess(cookies, csrf, ip)
        identity = UUID(target) if target else None
        body_type = USER_WRITES.get(action)
        if body_type:
            assert identity is not None
            return self._write_user(body_type.model_validate(data), identity, request), {}
        if action == "adminMailConfirm":
            return self._send(dto.AdminMailConfirm.model_validate(data), request), {}
        return self._read(action, data, identity, request), {}

    def _read(
        self, action: str, data: dict[str, Any], target: UUID | None, request: RequestAccess
    ) -> dict[str, Any]:
        """Проверить роль и прочитать данные в одном read-only RR снимке."""
        with Session(self.engine) as session, session.begin():
            session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
            q = Queries(session)
            now = self.clock()
            access = read_access(
                q,
                request.cookies,
                request.csrf,
                now,
                action in {"adminUsers", "adminJournal", "adminMailPreview"},
            )
            require_role(access.admin_role)
            match action:
                case "adminOverview":
                    return read.overview(q, now, dto.AdminPeriod.model_validate(data).period_days)
                case "adminUsers":
                    return read.users(q, dto.AdminUsersQuery.model_validate(data), now)
                case "adminJournal":
                    return read.journal(q, now, dto.AdminPage.model_validate(data).page)
                case "adminUser":
                    assert target is not None
                    return read.account_card(
                        q, target, now, dto.AdminPeriod.model_validate(data).period_days
                    )
                case "adminMailResult":
                    assert target is not None
                    result = read.mail_result(q, target, now)
                    if result is None:
                        raise Rejected("resource_not_found")
                    return read.journal_entry(result)
                case "adminMailPreview":
                    draft = dto.AdminMailDraft.model_validate(data)
                    return mail.preview(
                        access.account_id, now, draft, mail.audience(q, draft.target_id)
                    )
                case _:
                    raise ValueError("unknown_admin_action")

    def _write_user(
        self, change: UserChange, target: UUID, request: RequestAccess
    ) -> dict[str, bool]:
        """Сверить исполнителя и цель под locks; удалить только после service lock PDF."""
        owner_only = isinstance(change, dto.AdminRoleChange)
        proof = (
            verify_password(
                self.engine, request, change.current_password, self.clock, owner_only=owner_only
            )
            if isinstance(change, (dto.AdminDelete, dto.AdminRoleChange))
            else None
        )
        with Session(self.engine) as session, session.begin():
            q = Queries(session)
            if proof is None:
                access = read_access(q, request.cookies, request.csrf, self.clock(), True)
                require_role(access.admin_role)
            if isinstance(change, dto.AdminDelete):
                q.one(
                    "SELECT id FROM service_control WHERE id=:id FOR UPDATE", id=SERVICE_CONTROL_ID
                )
            ctx = locked_context(q, request, self.clock, target, owner_only=owner_only)
            if proof:
                require_current_proof(ctx, proof)
            assert ctx.account is not None
            return mutate_user(
                q,
                change,
                ctx.account["id"],
                ctx.now,
                target_account(q, target, change.email),
            )

    def _send(self, draft: dto.AdminMailConfirm, request: RequestAccess) -> dict[str, object]:
        """Подтвердить письмо, сериализуя массовые запуски до блокировки сессии."""
        with Session(self.engine) as session, session.begin():
            session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
            q = Queries(session)
            now = self.clock()
            access = read_access(q, request.cookies, request.csrf, now, True)
            require_role(access.admin_role)
            identity, _, original_content, _ = mail.receipt(draft.token, access.account_id)
            # Повтор читает уже принятый результат и не расходует бюджет проверки пароля.
            existing = mail.replay(q, identity, now, original_content, draft)
            if existing:
                return existing
        proof = None
        if draft.target_id is None:
            if draft.phrase != dto.BROADCAST_PHRASE or not draft.current_password:
                raise Rejected("admin_confirmation_required")
            proof = verify_password(self.engine, request, draft.current_password, self.clock)
        with Session(self.engine) as session, session.begin():
            q = Queries(session)
            if draft.target_id is None:
                q.one("SELECT singleton FROM admin_settings FOR UPDATE")
            ctx = locked_context(q, request, self.clock, draft.target_id)
            if proof:
                require_current_proof(ctx, proof)
            assert ctx.account is not None
            return mail.confirm(q, ctx.account["id"], ctx.now, draft)
