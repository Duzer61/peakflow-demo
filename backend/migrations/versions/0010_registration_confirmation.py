"""Редакции правовых документов в заявке и подтверждение в аккаунте."""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Добавить запись подтверждения, оставив прежние аккаунты без неё."""
    op.execute("""
        ALTER TABLE auth_flows
            ADD COLUMN terms_version text,
            ADD COLUMN privacy_version text,
            ADD COLUMN consent_version text;
        ALTER TABLE accounts
            ADD COLUMN terms_version text,
            ADD COLUMN privacy_version text,
            ADD COLUMN consent_version text,
            ADD COLUMN registration_accepted_at timestamptz,
            ADD CONSTRAINT accounts_registration_confirmation_complete CHECK (
                num_nonnulls(terms_version, privacy_version, consent_version,
                             registration_accepted_at) IN (0, 4)
            );
    """)


def downgrade() -> None:
    """Исключить откат схемы с потерей сохранённых подтверждений."""
    raise RuntimeError("Registration confirmation downgrade is intentionally unsupported")
