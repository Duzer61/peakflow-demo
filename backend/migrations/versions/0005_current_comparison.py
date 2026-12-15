"""Явная действующая настройка и закрытый итог пользовательских изменений за день."""

from datetime import date

from alembic import context, op
from sqlalchemy import text

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Перенести действовавшие на дату перехода значения, сохранив архив и ревизии."""
    op.execute("""
        ALTER TABLE comparison_settings
          ADD COLUMN mode text NOT NULL DEFAULT 'none'
            CHECK (mode IN ('none','predicted','personal')),
          ADD COLUMN height integer CHECK (height > 0),
          ADD COLUMN personal_pef integer CHECK (personal_pef BETWEEN 1 AND 999),
          ADD COLUMN last_personal_pef integer CHECK (last_personal_pef BETWEEN 1 AND 999),
          ADD CHECK (mode = 'personal' OR personal_pef IS NULL)
    """)
    op.execute("""
        CREATE TABLE comparison_daily_history (
            account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            changed_on date NOT NULL,
            birth_date date CHECK (birth_date >= DATE '1900-01-01'),
            sex text CHECK (sex IN ('male','female')),
            mode text NOT NULL CHECK (mode IN ('none','predicted','personal')),
            height integer CHECK (height > 0),
            personal_pef integer CHECK (personal_pef BETWEEN 1 AND 999),
            PRIMARY KEY (account_id, changed_on),
            CHECK (mode = 'personal' OR personal_pef IS NULL)
        )
    """)
    # Не добавляем день истории от имени пользователя. Старые переходы остаются
    # в исходных таблицах, но после однократного среза больше не влияют на расчёт.
    config = op.get_context().config
    cutoff = context.get_x_argument(as_dictionary=True).get("comparison_cutover_date")
    if cutoff is None and config is not None:
        cutoff = config.attributes.get("comparison_cutover_date")
    day = f"DATE '{date.fromisoformat(cutoff).isoformat()}'" if cutoff else "CURRENT_DATE"
    op.execute(
        text(f"""
        INSERT INTO comparison_settings (account_id, mode, height, last_personal_pef)
        SELECT a.id,
            COALESCE((SELECT value FROM mode_history WHERE account_id=a.id
                AND (effective_on IS NULL OR effective_on <= {day})
                ORDER BY effective_on DESC NULLS LAST LIMIT 1), 'none'),
            (SELECT value FROM height_history WHERE account_id=a.id
                AND (effective_on IS NULL OR effective_on <= {day})
                ORDER BY effective_on DESC NULLS LAST LIMIT 1),
            (SELECT value FROM personal_history WHERE account_id=a.id
                AND (effective_on IS NULL OR effective_on <= {day})
                ORDER BY effective_on DESC NULLS LAST LIMIT 1)
        FROM accounts a
        ON CONFLICT (account_id) DO UPDATE SET mode=EXCLUDED.mode, height=EXCLUDED.height,
            last_personal_pef=EXCLUDED.last_personal_pef
    """)
    )
    op.execute(
        "UPDATE comparison_settings SET personal_pef=last_personal_pef WHERE mode='personal'"
    )


def downgrade() -> None:
    """Сохранить действующие настройки и закрытую историю при возврате кода."""
    raise RuntimeError("Current comparison downgrade is intentionally unsupported")
