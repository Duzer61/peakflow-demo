"""Смещение зоны заказа для готового PDF независимо от срока хранения снимка."""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Добавить метаданные для новых файлов. Старые готовые файлы используют UTC."""
    op.execute("ALTER TABLE report_jobs ADD COLUMN ready_utc_offset_seconds integer")


def downgrade() -> None:
    """Не терять смещения готовых файлов при возврате версии приложения."""
    raise RuntimeError("Report ready offset downgrade is intentionally unsupported")
