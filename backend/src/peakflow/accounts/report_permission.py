"""Операции над общим правом освобождения от PDF-квот."""

import argparse
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from peakflow.admin.journal import record
from peakflow.config import load_settings
from peakflow.db.queries import Queries


def write_report_quota_exempt(
    q: Queries, account_id: UUID, enabled: bool, now: datetime, actor: UUID | None
) -> None:
    """Сохранить право под account lock и записать изменение без своего commit."""
    changed = q.one(
        "UPDATE accounts SET report_quota_exempt=:enabled WHERE id=:id "
        "AND report_quota_exempt<>:enabled RETURNING id",
        id=account_id,
        enabled=enabled,
    )
    if changed:
        record(q, now, "pdf_quota", actor=actor, target=account_id, pdf_exempt=enabled)


def set_report_quota_exempt(engine: Engine, account_id: UUID, enabled: bool) -> None:
    """
    Изменить право живого UUID под account lock и commit.

    Тот же lock удерживает PDF admission. Отзыв не вклинивается между
    проверкой права и принятием задания.
    """
    with Session(engine) as session, session.begin():
        q = Queries(session)
        row = q.one(
            "SELECT id FROM accounts WHERE id=:id AND deleted_at IS NULL FOR UPDATE",
            id=account_id,
        )
        if row is None:
            raise ValueError("account_not_found")
        write_report_quota_exempt(q, account_id, enabled, datetime.now(UTC), None)


def account_uuid(value: str) -> UUID:
    """Отклонить неверный идентификатор, не повторяя произвольный операторский ввод."""
    try:
        return UUID(value)
    except ValueError:
        raise argparse.ArgumentTypeError("Expected account UUID") from None


def main() -> None:
    """Разрешить локальному оператору grant/revoke по UUID без вывода профиля."""
    parser = argparse.ArgumentParser(description="Manage PDF quota exemption by account UUID")
    parser.add_argument("action", choices=("grant", "revoke"))
    parser.add_argument("account_id", type=account_uuid)
    args = parser.parse_args()
    engine = create_engine(load_settings().database_url, hide_parameters=True)
    try:
        set_report_quota_exempt(engine, args.account_id, args.action == "grant")
        print(f"{args.account_id}: PDF quota exemption {args.action}")
    except ValueError:
        parser.exit(1, "account_not_found\n")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
