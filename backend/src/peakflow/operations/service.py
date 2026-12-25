"""Выдача, admission/replay и receipt в транзакции предметного сценария."""

import hmac
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import RowMapping

from peakflow.errors import Rejected
from peakflow.operations.models import (
    ACCOUNT_BOUND_KINDS,
    OperationContext,
    OperationKind,
    Permit,
    ReceiptDetails,
)
from peakflow.operations.repository import OperationRepository
from peakflow.security.primitives import auth_key_id, canonical, mac
from peakflow.security.signing import sign, unsign

# Версия и ID ключа входят в уже выданные подписанные permits.
PERMIT_VERSION = 1
# Новое действие принимается в пределах часа от выдачи.
PERMIT_TTL = timedelta(hours=1)


class Operations:
    """Обрабатывать полномочия без доступа к auth-контексту и без своего commit."""

    def __init__(self, repository: OperationRepository) -> None:
        """Сохранить репозиторий текущей Session; SQL при создании не выполняется."""
        self.repo = repository

    def issue(self, ctx: OperationContext, data: dict[str, Any]) -> dict[str, Any]:
        """Сверить аккаунт формы со свежим контекстом под locks и выдать permit без записи."""
        kind = data["kind"]
        account_id = str(ctx.account_id) if ctx.account_id else None
        expected_account_id = data.get("expected_account_id")
        if kind in ACCOUNT_BOUND_KINDS or expected_account_id is not None:
            if account_id is None:
                raise Rejected("authentication_required")
            if expected_account_id != account_id:
                raise Rejected("account_context_changed")
        identity, expiry = str(uuid4()), ctx.now + PERMIT_TTL
        payload = {
            "v": PERMIT_VERSION,
            "key": auth_key_id(),
            "id": identity,
            "browser": str(ctx.browser_id),
            "account": account_id,
            "security": ctx.security_revision,
            "kind": kind,
            "target": data["target_id"],
            "issued": ctx.now.timestamp(),
            "expires": expiry.timestamp(),
        }
        return {"operation_id": identity, "permit": sign(payload), "expires_at": expiry.isoformat()}

    def admit(
        self, ctx: OperationContext, data: dict[str, Any], kind: OperationKind, target: str | None
    ) -> tuple[Permit, RowMapping | None]:
        """
        Проверить MAC/назначение/срок до receipt, затем прежние права нового эффекта.

        Вызывающий сценарий держит browser lock в Session репозитория и передаёт
        свежий момент после ожидания. Совпавший receipt возвращается до проверки
        прежнего account, но не даёт права на новый эффект или выпуск cookie.
        Истёкший permit отклоняется и после физического удаления receipt.
        """
        try:
            operation = data["operation"]
            payload = unsign(operation["permit"])
            if (
                payload["v"] != PERMIT_VERSION
                or payload["key"] != auth_key_id()
                or payload["id"] != str(operation["operation_id"])
                or payload["browser"] != str(ctx.browser_id)
                or payload["kind"] != kind
                or payload["target"] != target
                or payload["issued"] > ctx.now.timestamp()
                or payload["expires"] <= ctx.now.timestamp()
            ):
                raise ValueError
        except ValueError, KeyError, TypeError:
            raise Rejected("operation_expired") from None
        # Капча подтверждает новое действие; смена её токена не меняет смысл replay.
        semantic = {k: v for k, v in data.items() if k not in ("operation", "captcha")}
        request_digest = mac("payload", canonical(semantic))
        permit = Permit(
            payload["id"],
            payload["account"],
            kind,
            target,
            datetime.fromtimestamp(payload["expires"], tz=ctx.now.tzinfo),
            request_digest,
        )
        receipt = self.repo.find(ctx, permit.operation_id)
        if receipt:
            if not hmac.compare_digest(bytes(receipt["request_digest"]), request_digest):
                raise Rejected("operation_payload_changed")
            return permit, receipt
        # Минимальный receipt доступен после logout; это не разрешает новый эффект.
        if payload["account"] is not None and (
            ctx.account_id is None
            or payload["account"] != str(ctx.account_id)
            or payload["security"] != ctx.security_revision
        ):
            raise Rejected("authentication_required")
        return permit, None

    def receipt(
        self, ctx: OperationContext, permit: Permit, details: ReceiptDetails
    ) -> dict[str, Any]:
        """Сохранить эффект и ревизии атомарно; контекст передан ПОСЛЕ эффекта."""
        self.repo.save(ctx, permit, details)
        return self.result(ctx, permit.operation_id)

    def result(self, ctx: OperationContext, identity: str) -> dict[str, Any]:
        """Прочитать минимальный результат исходного browser без выпуска cookie."""
        row = self.repo.available(ctx, identity)
        if not row:
            raise Rejected("operation_unknown")
        return {
            "operation_id": identity,
            "state": "committed",
            "resource_id": str(row["resource_id"]) if row["resource_id"] else None,
            "resource_revision": row["resource_revision"],
            "measurements_revision": row["measurements_revision"],
            "comparison_revision": row["comparison_revision"],
        }
