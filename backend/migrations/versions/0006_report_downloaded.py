"""Подтверждение скачивания владельцем хранится с карточкой PDF."""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Добавить признак без изменения существующих файлов и сроков."""
    op.execute("ALTER TABLE report_jobs ADD COLUMN downloaded boolean NOT NULL DEFAULT false")


def downgrade() -> None:
    """Сохранить историю подтверждений при возврате кода."""
    raise RuntimeError("Report download acknowledgement downgrade is intentionally unsupported")
