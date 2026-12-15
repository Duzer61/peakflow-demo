"""Накопительный счётчик успешных реальных проверок капчи."""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Начать новый счётчик без изменения данных, прав и операторского отключения."""
    op.execute("""
        CREATE TABLE captcha_usage (
            singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
            successful bigint NOT NULL DEFAULT 0 CHECK (successful >= 0)
        );
        INSERT INTO captcha_usage DEFAULT VALUES;
    """)


def downgrade() -> None:
    """Не терять накопленные показания при возврате кода."""
    raise RuntimeError("Captcha usage downgrade is intentionally unsupported")
