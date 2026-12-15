"""Создать исходную схему этапа 1 из неизменяемой DDL-ревизии."""

from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Применить только простые DDL statements, без процедур и runtime-подстановок."""
    source = Path(__file__).with_suffix(".sql").read_text(encoding="utf-8")
    for statement in source.split(";"):
        if statement.strip():
            op.execute(statement)


def downgrade() -> None:
    """Запретить разрушительный автоматический возврат схемы с данными."""
    raise RuntimeError("Initial schema downgrade is intentionally unsupported")
