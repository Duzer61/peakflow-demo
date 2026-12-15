"""Добавить безопасную числовую причину отказа согласованного PDF-снимка."""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Аддитивно расширить карточку/ошибки, не меняя исходную 0001 и дневник."""
    op.execute(
        "ALTER TABLE report_jobs ADD COLUMN comment_codepoints integer "
        "CHECK (comment_codepoints >= 0)"
    )
    op.execute("ALTER TABLE report_jobs DROP CONSTRAINT report_jobs_error_code_check")
    op.execute(
        "ALTER TABLE report_jobs ADD CONSTRAINT report_jobs_error_code_check "
        "CHECK (error_code IN ('report_timeout','report_render_failed','report_file_lost',"
        "'report_format_unsupported','report_comments_limit','report_empty'))"
    )


def downgrade() -> None:
    """Не удалять диагностические данные автоматическим downgrade."""
    raise RuntimeError("Report schema downgrade is intentionally unsupported")
