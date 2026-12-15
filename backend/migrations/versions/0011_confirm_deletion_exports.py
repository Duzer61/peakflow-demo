"""Подтверждения выгрузки отметок удаления за пределы сервера."""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Оставить все существующие отметки в очереди до подтверждения S3."""
    op.execute("""
        ALTER TABLE backup_account_deletions ADD COLUMN exported_at timestamptz;
        CREATE INDEX backup_account_deletions_pending
            ON backup_account_deletions (deleted_at, account_id) WHERE exported_at IS NULL;
    """)


def downgrade() -> None:
    """Исключить откат с потерей подтверждений и состояния очереди."""
    raise RuntimeError("Deletion export confirmation downgrade is intentionally unsupported")
