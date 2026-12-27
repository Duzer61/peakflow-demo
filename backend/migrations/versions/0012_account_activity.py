"""Журнал активности, отметки аккаунта и подтверждение отмены удаления."""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Начать сбор без заполнения историей дневника или входов."""
    op.execute("""
        ALTER TABLE accounts
            ADD COLUMN activity_at timestamptz,
            ADD COLUMN archived_activity_at timestamptz;
        ALTER TABLE operation_receipts ADD COLUMN deletion_undone boolean NOT NULL DEFAULT false;

        CREATE TABLE activity_events (
            account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            kind text NOT NULL CHECK (kind IN (
                'measurement_create', 'measurement_update', 'measurement_delete', 'report_ready'
            )),
            operation_id uuid NOT NULL,
            occurred_at timestamptz NOT NULL,
            cancelled boolean NOT NULL DEFAULT false CHECK (
                NOT cancelled OR kind = 'measurement_delete'
            ),
            PRIMARY KEY (account_id, kind, operation_id)
        );
        CREATE INDEX activity_events_time
            ON activity_events (occurred_at, account_id, kind, operation_id);
        CREATE INDEX activity_events_account_time
            ON activity_events (account_id, occurred_at DESC) INCLUDE (kind) WHERE NOT cancelled;

        CREATE TABLE activity_cleanup (
            singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
            next_start_at timestamptz,
            draining boolean NOT NULL DEFAULT false
        );
        INSERT INTO activity_cleanup DEFAULT VALUES;
    """)


def downgrade() -> None:
    """Исключить откат с потерей собранной статистики."""
    raise RuntimeError("Account activity downgrade is intentionally unsupported")
