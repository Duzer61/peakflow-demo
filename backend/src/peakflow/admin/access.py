"""Повторная проверка административного доступа и пароля в транзакциях запроса."""

import hmac
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from peakflow.accounts.roles import AdminRole
from peakflow.auth.access import read_access
from peakflow.auth.context import Context
from peakflow.auth.passwords import password_matches
from peakflow.auth.rates import Rates, collect_subjects
from peakflow.db.queries import Queries
from peakflow.errors import Rejected


@dataclass(frozen=True, repr=False)
class RequestAccess:
    """Данные транспорта для повторного допуска, без сохранения за запросом."""

    cookies: dict[str, str]
    csrf: str
    ip: str


@dataclass(frozen=True, repr=False)
class PasswordProof:
    """Хеш и версия безопасности, к которым относится проверенный пароль."""

    account_id: UUID
    encoded: str
    revision: int


def require_role(role: AdminRole | None, owner_only: bool = False) -> None:
    """Проверить подходящую активную роль, включая различие owner/admin."""
    if role is None or (owner_only and role != "owner"):
        raise Rejected("admin_forbidden")


def locked_context(
    q: Queries,
    request: RequestAccess,
    clock: Callable[[], datetime],
    target: UUID | None = None,
    *,
    owner_only: bool = False,
) -> Context:
    """Взять browser → аккаунты по UUID → session и проверить свежие права и CSRF."""
    ctx = Context(q, request.cookies, clock(), [target] if target else None)
    ctx.retime(clock())
    ctx.require_account()
    require_role(ctx.admin_role(), owner_only)
    if not hmac.compare_digest(ctx.csrf(), request.csrf):
        raise Rejected("csrf_failed")
    return ctx


def verify_password(
    engine: Engine,
    request: RequestAccess,
    password: str,
    clock: Callable[[], datetime],
    *,
    owner_only: bool = False,
) -> PasswordProof:
    """Зарезервировать прежний бюджет auth, проверить Argon2 без SQL locks и учесть исход."""
    with Session(engine) as session, session.begin():
        q = Queries(session)
        access = read_access(q, request.cookies, request.csrf, clock(), True)
        require_role(access.admin_role, owner_only)
        rates = Rates(q, clock(), collect_subjects(q, {}, None, request.cookies, request.ip))
        ctx = locked_context(q, request, clock, owner_only=owner_only)
        assert ctx.account is not None
        address_key = ctx.account["email_key"]
        rates.now = ctx.now
        rates.for_address(address_key).password_budget()
        proof = PasswordProof(
            ctx.account["id"], ctx.account["password_hash"], ctx.account["security_revision"]
        )
    matched = password_matches(proof.encoded, password)
    with Session(engine) as session, session.begin():
        q = Queries(session)
        rates = Rates(q, clock(), [("address", address_key)])
        rates.password_result(matched)
    if not matched:
        raise Rejected("credentials_invalid")
    return proof


def require_current_proof(ctx: Context, proof: PasswordProof) -> None:
    """После Argon2 повторно сверить проверенную учётную запись и её версию."""
    assert ctx.account is not None
    if (
        proof.account_id != ctx.account["id"]
        or proof.revision != ctx.account["security_revision"]
        or proof.encoded != ctx.account["password_hash"]
    ):
        raise Rejected("credentials_invalid")
