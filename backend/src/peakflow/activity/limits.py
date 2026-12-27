"""Периоды административной статистики и срок хранения событий."""

from datetime import UTC, datetime, timedelta
from enum import IntEnum


class ActivityPeriod(IntEnum):
    """Разрешённые API периоды в сутках по серверному времени."""

    WEEK = 7
    MONTH = 30


DEFAULT_PERIOD = ActivityPeriod.WEEK
CLEANUP_INTERVAL = timedelta(days=1)
CLEANUP_BATCH_SIZE = 500


def window_start(now: datetime, period: ActivityPeriod) -> datetime:
    """Отсчитать полные сутки, независимо от смены часового пояса или DST."""
    return now.astimezone(UTC) - timedelta(days=period)
