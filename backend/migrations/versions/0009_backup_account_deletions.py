"""Отметки об удалении аккаунтов для исключения при восстановлении копии."""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Сохранить UUID и время для ещё не очищенных аккаунтов и новых удалений."""
    op.execute("""
        CREATE TABLE backup_account_deletions (
            account_id uuid PRIMARY KEY,
            deleted_at timestamptz NOT NULL
        );
        INSERT INTO backup_account_deletions (account_id, deleted_at)
        SELECT id, deleted_at FROM accounts WHERE deleted_at IS NOT NULL;
    """)


def downgrade() -> None:
    """Исключить откат схемы с потерей отметок об удалении аккаунтов."""
    raise RuntimeError("Backup account deletions downgrade is intentionally unsupported")
