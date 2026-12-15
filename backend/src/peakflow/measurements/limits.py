"""Единственные определения статических ограничений измерений."""

from datetime import date

PEF_MIN = 1
PEF_MAX = 999
COMMENT_MAX = 500
MEASUREMENT_MIN_DATE = date(2010, 1, 1)
# Страница включает полные дни. Ещё одна дата нужна только для next_cursor.
HISTORY_DAYS = 14
HISTORY_LOOKAHEAD_DAYS = HISTORY_DAYS + 1
RANGE_YEARS = 5
