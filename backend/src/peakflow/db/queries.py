"""Тонкая SQL-обёртка Session; транзакция принадлежит сценарию, параметры скрыты."""

from typing import Any

from sqlalchemy import RowMapping, text
from sqlalchemy.orm import Session

# Миграция создаёт единственную строку для общей блокировки и fencing.
SERVICE_CONTROL_ID = 1


class Queries:
    """SQL без независимого commit и без второго описания схемы."""

    def __init__(self, session: Session) -> None:
        """Сохранить Session вызывающего сценария без SQL или собственного commit."""
        self.session = session

    def execute(self, sql: str, **values: Any) -> None:
        """Выполнить внутренний параметризованный SQL без commit и возврата строк."""
        self.session.execute(text(sql), values)

    def one(self, sql: str, **values: Any) -> RowMapping | None:
        """
        Вернуть RowMapping или None; несколько строк дают MultipleResultsFound.

        SQL только внутренний, значения передаются параметрами. Транзакция
        остаётся у сценария; результат/исключение не предназначены для журнала.
        """
        return self.session.execute(text(sql), values).mappings().one_or_none()

    def rows(self, sql: str, **values: Any) -> list[RowMapping]:
        """Материализовать все строки внутреннего SQL; предел задаёт сам запрос."""
        return list(self.session.execute(text(sql), values).mappings())
