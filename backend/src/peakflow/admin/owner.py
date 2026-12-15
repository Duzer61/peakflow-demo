"""Отдельные операторские команды назначения и снятия владельца."""

import argparse
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Engine, RowMapping, create_engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from peakflow.accounts.roles import AccountRole
from peakflow.admin.journal import record
from peakflow.auth.email import canonical_email
from peakflow.config import load_settings
from peakflow.db.queries import Queries


def write_role(
    q: Queries, target: RowMapping, new_role: AccountRole, now: datetime, actor: UUID | None
) -> None:
    """Изменить уже заблокированный аккаунт и отразить переход в журнале."""
    q.execute(
        "UPDATE accounts SET role=:role,role_revision=role_revision+1 WHERE id=:id",
        id=target["id"],
        role=new_role,
    )
    record(
        q,
        now,
        "role",
        actor=actor,
        target=target["id"],
        old_role=target["role"],
        new_role=new_role,
    )


def change_owner(engine: Engine, identity: UUID, email: str, grant: bool, now: datetime) -> None:
    """Сериализовать команды, сверить цель и сохранить хотя бы одного владельца."""
    with Session(engine) as session, session.begin():
        q = Queries(session)
        # Общий lock берётся до account lock. UI может менять только user/admin.
        q.one("SELECT singleton FROM admin_settings FOR UPDATE")
        target = q.one(
            "SELECT id,email,role FROM accounts WHERE id=:id AND deleted_at IS NULL FOR UPDATE",
            id=identity,
        )
        if not target or target["email"] != email:
            raise ValueError("owner_target_changed")
        if grant == (target["role"] == "owner"):
            raise ValueError("owner_role_unchanged")
        if not grant and not q.one(
            "SELECT id FROM accounts WHERE role='owner' AND deleted_at IS NULL AND id<>:id LIMIT 1",
            id=identity,
        ):
            raise ValueError("last_owner")
        write_role(q, target, "owner" if grant else "user", now, None)


def run_command(grant: bool) -> None:
    """Показать точную цель оператору и получить явное подтверждение до записи."""
    parser = argparse.ArgumentParser(
        description="Grant owner role by confirmed email"
        if grant
        else "Revoke owner role by confirmed email"
    )
    parser.add_argument("email")
    args = parser.parse_args()
    engine = create_engine(load_settings().database_url, hide_parameters=True)
    try:
        _, key = canonical_email(args.email)
        with Session(engine) as session:
            target = Queries(session).one(
                "SELECT id,email FROM accounts WHERE email_key=:key AND deleted_at IS NULL",
                key=key,
            )
        if target is None:
            raise ValueError("account_not_found")
        print(f"{target['email']}  {target['id']}")
        if input("Type YES to confirm: ") == "YES":
            change_owner(engine, target["id"], target["email"], grant, datetime.now(UTC))
            print("Owner role updated.")
        else:
            print("Cancelled.")
    except EOFError, KeyboardInterrupt:
        parser.exit(1, "\nCancelled.\n")
    except DBAPIError:
        parser.exit(1, "storage_unavailable\n")
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    finally:
        engine.dispose()
