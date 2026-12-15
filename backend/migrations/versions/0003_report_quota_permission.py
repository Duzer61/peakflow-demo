"""Отдельное операторское право только на освобождение от PDF-квот."""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Новые и существующие аккаунты не получают право автоматически."""
    op.execute("ALTER TABLE accounts ADD COLUMN report_quota_exempt boolean NOT NULL DEFAULT false")


def downgrade() -> None:
    """Не отзывать сохранённые права неявным откатом схемы."""
    raise RuntimeError("Permission downgrade is intentionally unsupported")
