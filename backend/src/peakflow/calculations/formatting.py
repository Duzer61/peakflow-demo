"""Одинаковое числовое отображение экрана и PDF."""

from fractions import Fraction

# Ниже этой точной доли сводное и месячное среднее недоступно.
COVERAGE_MIN_PERCENT = 50


def half_up(value: Fraction) -> int:
    """Округлить неотрицательное рациональное число, половину вверх."""
    if value < 0:
        raise ValueError("negative_display_value")
    return (2 * value.numerator + value.denominator) // (2 * value.denominator)


def coverage_display(count: int, expected: int) -> str:
    """Не переносить округлённую заполненность через 0, 50 и 100 процентов."""
    if expected <= 0 or not 0 <= count <= expected:
        raise ValueError("coverage_invalid")
    percent = Fraction(100 * count, expected)
    rounded = half_up(percent)
    if 0 < percent and rounded == 0:
        return "<1%"
    if percent < COVERAGE_MIN_PERCENT and rounded == COVERAGE_MIN_PERCENT:
        return f"<{COVERAGE_MIN_PERCENT}%"
    if percent < 100 and rounded == 100:
        return "<100%"
    return f"{rounded}%"


def share_display(count: int, total: int) -> str:
    """Независимо округлить долю с ≈ при нецелом точном проценте."""
    if total <= 0 or not 0 <= count <= total:
        raise ValueError("share_invalid")
    percent = Fraction(count * 100, total)
    prefix = "≈" if percent.denominator != 1 else ""
    return f"{prefix}{half_up(percent)}%"
