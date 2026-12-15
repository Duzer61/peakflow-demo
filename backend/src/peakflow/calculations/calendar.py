"""Календарные DATE не зависят от зоны после сохранения."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from peakflow.measurements.limits import MEASUREMENT_MIN_DATE, RANGE_YEARS

from .models import Detail, DetailPreference


def full_years(birth_date: date, on: date) -> int:
    """Вернуть полные годы; 29 февраля в невисокосном году меняется 1 марта."""
    if birth_date > on:
        raise ValueError("birth_date_after_measurement")
    return on.year - birth_date.year - ((on.month, on.day) < (birth_date.month, birth_date.day))


def range_end_limit(start: date) -> date:
    """Вернуть последний включённый день пяти календарных лет."""
    try:
        anniversary = start.replace(year=start.year + RANGE_YEARS)
    except ValueError:
        anniversary = start.replace(year=start.year + RANGE_YEARS, month=3, day=1)
    return anniversary - timedelta(days=1)


def validate_range(start: date, end: date, today: date) -> None:
    """Отклонить нижнюю границу, обратный, будущий и слишком длинный диапазон."""
    if start < MEASUREMENT_MIN_DATE or not start <= end <= today:
        raise ValueError("range_invalid")
    try:
        limit = range_end_limit(start)
    except ValueError as error:
        raise ValueError("range_invalid") from error
    if end > limit:
        raise ValueError("range_invalid")


def local_today(server_time: datetime, timezone: str) -> date:
    """Перевести переданное aware-время в IANA-дату без обращения к часам."""
    if server_time.utcoffset() is None:
        raise ValueError("server_time_naive")
    try:
        zone = ZoneInfo(timezone)
    except (ValueError, ZoneInfoNotFoundError) as error:
        raise ValueError("timezone_unknown") from error
    return server_time.astimezone(zone).date()


# Эти пределы также передаются форме веба и PDF через контракт.
SEPARATE_PERIODS_MAX_DAYS = 10
MANUAL_MONTHS_MIN_DAYS = 31
AUTO_MONTHS_MIN_DAYS = 91


def resolve_detail(days: int, requested: DetailPreference) -> Detail:
    """Выбрать общую детализацию по числу включённых календарных дней."""
    if requested == "months":
        if days < MANUAL_MONTHS_MIN_DAYS:
            raise ValueError("range_invalid")
        return "months"
    if requested == "auto" and days >= AUTO_MONTHS_MIN_DAYS:
        return "months"
    if requested == "periods" or days <= SEPARATE_PERIODS_MAX_DAYS:
        return "periods"
    return "days"
