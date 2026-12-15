"""Самостоятельные сценарии HTTP operations с прежним порядком auth/квот locks."""

import hmac
from collections.abc import Callable
from datetime import datetime
from typing import Any

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from peakflow.auth.access import operation_context
from peakflow.auth.context import Context
from peakflow.auth.rates import Rates, collect_subjects
from peakflow.config import load_settings
from peakflow.db.queries import Queries
from peakflow.errors import Rejected
from peakflow.operations.repository import OperationRepository
from peakflow.operations.service import Operations


class OperationService:
    """Владеть транзакцией выдачи permit/чтения результата, без AuthService."""

    def __init__(self, engine: Engine, *, clock: Callable[[], datetime] | None = None) -> None:
        """Сохранить engine и часы приложения без SQL и дорогой подготовки."""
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
        """Сохранить прежние subjects→browser→account→session locks и свежий срок."""
        if action == "permit" and origin != load_settings().origin:
            raise Rejected("origin_rejected")
        now = self.clock() if self.clock else now
        with Session(self.engine) as session, session.begin():
            queries = Queries(session)
            subjects = collect_subjects(queries, data, target, cookies, ip)
            # Выдача/чтение прежде брали эти locks без расхода событий. Не убираем их при переносе.
            Rates(queries, now, subjects)
            ctx = Context(queries, cookies, now, [v for k, v in subjects if k == "account"])
            ctx.retime(self.clock() if self.clock else now)
            ctx.require_browser()
            operations = Operations(OperationRepository(session))
            if action == "permit":
                if not hmac.compare_digest(ctx.csrf(), csrf):
                    raise Rejected("csrf_failed")
                return operations.issue(operation_context(ctx), data), {}
            assert action == "operation" and target is not None
            return operations.result(operation_context(ctx), target), {}
