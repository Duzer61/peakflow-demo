"""Миграции используют реквизиты выбранного профиля без project dotenv и SQL-логов."""

from alembic import context
from sqlalchemy import create_engine

from peakflow.config import load_settings


def run() -> None:
    """Исполнить миграцию с внешней транзакцией или экспортировать SQL без сети."""
    if context.is_offline_mode():
        context.configure(url="postgresql+psycopg://", literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
        return
    supplied = context.config.attributes.get("connection")
    if supplied is not None:
        context.configure(connection=supplied)
        with context.begin_transaction():
            context.run_migrations()
        return
    engine = create_engine(load_settings().database_url, echo=False, hide_parameters=True)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run()
