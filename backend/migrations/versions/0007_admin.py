"""Роли, явные входы и обезличенные результаты административных операций."""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Начать сбор с момента миграции, сохранив данные и полномочия обычных сессий."""
    op.execute("""
        ALTER TABLE accounts
            ADD COLUMN role text NOT NULL DEFAULT 'user'
                CHECK (role IN ('user', 'admin', 'owner')),
            ADD COLUMN role_revision bigint NOT NULL DEFAULT 0,
            ADD COLUMN email_revision bigint NOT NULL DEFAULT 0,
            ADD COLUMN last_login_at timestamptz;
        ALTER TABLE sessions ADD COLUMN admin_role_revision bigint;
        CREATE TABLE admin_settings (
            singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
            login_tracking_started_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        INSERT INTO admin_settings DEFAULT VALUES;
        CREATE TABLE admin_journal (
            id uuid PRIMARY KEY,
            occurred_at timestamptz NOT NULL,
            kind text NOT NULL CHECK (kind IN (
                'role', 'pdf_quota', 'deletion', 'deletion_notice', 'single_mail', 'broadcast'
            )),
            source text NOT NULL CHECK (source IN ('admin', 'terminal')),
            actor_id uuid,
            target_id uuid,
            old_role text,
            new_role text,
            pdf_exempt boolean,
            total integer,
            pending integer,
            accepted integer NOT NULL DEFAULT 0,
            failed integer NOT NULL DEFAULT 0,
            unknown integer NOT NULL DEFAULT 0,
            skipped integer NOT NULL DEFAULT 0,
            CHECK ((source = 'terminal') = (actor_id IS NULL)),
            CHECK (
                (total IS NULL AND pending IS NULL)
                OR (total > 0 AND pending >= 0 AND
                    total = pending + accepted + failed + unknown + skipped)
            )
        );
        CREATE INDEX admin_journal_recent ON admin_journal (occurred_at DESC, id DESC);
        CREATE INDEX admin_journal_single ON admin_journal (target_id, occurred_at DESC, id DESC)
            WHERE kind = 'single_mail';
        CREATE UNIQUE INDEX admin_single_broadcast ON admin_journal (kind)
            WHERE kind = 'broadcast' AND pending > 0;
        ALTER TABLE mail_jobs
            DROP CONSTRAINT mail_jobs_kind_check,
            DROP CONSTRAINT mail_jobs_check1,
            ADD COLUMN admin_operation_id uuid REFERENCES admin_journal(id),
            ADD COLUMN admin_recipient_id uuid,
            ADD CONSTRAINT mail_jobs_kind_check
                CHECK (kind IN ('code', 'security_notice', 'admin_message')),
            ADD CONSTRAINT mail_jobs_send_window CHECK (
                (kind = 'code' AND send_until <= event_at + interval '2 minutes')
                OR (kind <> 'code' AND send_until <= event_at + interval '1 day')
            ),
            ADD CONSTRAINT mail_jobs_admin_binding CHECK (
                (kind = 'admin_message') = (admin_recipient_id IS NOT NULL)
                AND (admin_recipient_id IS NULL OR admin_operation_id IS NOT NULL)
            );
        CREATE INDEX mail_admin_operation ON mail_jobs (admin_operation_id)
            WHERE admin_operation_id IS NOT NULL;
    """)


def downgrade() -> None:
    """Не удалять роли и историю при возврате кода."""
    raise RuntimeError("Admin migration downgrade is intentionally unsupported")
