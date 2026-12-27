"""SQL подтверждений в переданной Session; собственного commit нет."""

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import RowMapping
from sqlalchemy.orm import Session

from peakflow.db.queries import Queries
from peakflow.operations.models import OperationContext, Permit, ReceiptDetails

# Receipt остаётся доступен для сверки ещё час после истечения permit.
RECEIPT_RETENTION_AFTER_PERMIT = timedelta(hours=1)


class OperationRepository:
    """Читать и писать только минимальные receipts в транзакции сценария."""

    def __init__(self, session: Session) -> None:
        """Сохранить тонкую SQL-обёртку без запросов и открытия транзакции."""
        self.queries = Queries(session)

    def find(self, ctx: OperationContext, identity: str) -> RowMapping | None:
        """Найти receipt под уже взятым browser lock до проверки нового эффекта."""
        return self.queries.one(
            "SELECT * FROM operation_receipts WHERE browser_id=:browser AND operation_id=:id",
            browser=ctx.browser_id,
            id=identity,
        )

    def available(self, ctx: OperationContext, identity: str) -> RowMapping | None:
        """Вернуть только ещё доступный результат исходному browser."""
        return self.queries.one(
            "SELECT * FROM operation_receipts "
            "WHERE browser_id=:browser AND operation_id=:id AND cleanup_at>:now",
            browser=ctx.browser_id,
            id=identity,
            now=ctx.now,
        )

    def claim_deletion(self, ctx: OperationContext, identity: UUID) -> datetime | None:
        """Связать одну отмену с живым подтверждением того же браузера и аккаунта."""
        row = self.queries.one(
            "UPDATE operation_receipts SET deletion_undone=true "
            "WHERE browser_id=:browser AND operation_id=:id AND account_id=:owner "
            "AND kind='measurement_delete' AND cleanup_at>:now AND NOT deletion_undone "
            "RETURNING committed_at",
            browser=ctx.browser_id,
            id=identity,
            owner=ctx.account_id,
            now=ctx.now,
        )
        committed: datetime | None = row["committed_at"] if row else None
        return committed

    def save(self, ctx: OperationContext, permit: Permit, details: ReceiptDetails) -> None:
        """Записать фактического владельца после эффекта; commit остаётся у сценария."""
        self.queries.execute(
            "INSERT INTO operation_receipts "
            "(browser_id,operation_id,account_id,kind,target_id,request_digest,"
            "resource_id,resource_revision,measurements_revision,comparison_revision,"
            "admitted_at,permit_expires_at,committed_at,cleanup_at) "
            "VALUES (:browser,:id,:account,:kind,:target,:digest,:resource,:revision,"
            ":measurements,:comparison,:now,:expiry,:now,:cleanup)",
            browser=ctx.browser_id,
            id=permit.operation_id,
            account=ctx.account_id,
            kind=permit.kind,
            target=permit.target_id,
            digest=permit.request_digest,
            resource=details.resource_id,
            revision=details.resource_revision,
            measurements=details.measurements_revision,
            comparison=details.comparison_revision,
            now=ctx.now,
            expiry=permit.expires_at,
            cleanup=permit.expires_at + RECEIPT_RETENTION_AFTER_PERMIT,
        )
