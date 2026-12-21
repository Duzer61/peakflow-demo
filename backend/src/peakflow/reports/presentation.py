"""Локализованные даты и объяснения сохранённых результатов без пересчёта."""

from collections import Counter
from datetime import date, datetime
from zoneinfo import ZoneInfo

from peakflow.calculations.methods import (
    MINI_WRIGHT_CHART,
    NUNN_GREGG_EU_METHOD_ID,
    NUNN_GREGG_STUDY,
    WRIGHT_EU_CONVERSION,
    WRIGHT_EU_CONVERSION_REFERENCE,
)
from peakflow.calculations.models import Detail, Period
from peakflow.contract.common import Language
from peakflow.contract.reports import ReportAppearance
from peakflow.reports.chart_style import DEFAULT_PERIOD_LINE_STYLE, PeriodLineStyle
from peakflow.reports.model import ACTIVE_BASIS_FORMAT, ReportModel

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
PERIOD_AXIS_SUFFIXES: dict[Language, dict[Period, str]] = {
    "ru": {"am": "У", "pm": "В"},
    "en": {"am": "AM", "pm": "PM"},
}
COMPACT_PERIOD_AXIS_SUFFIXES: dict[Language, dict[Period, str]] = {
    "ru": PERIOD_AXIS_SUFFIXES["ru"],
    "en": {"am": "A", "pm": "P"},
}
REASONS = {
    "not_configured": ("Сравнение не настроено", "Comparison is not configured"),
    "parameters_missing": ("Не заданы необходимые параметры", "Required parameters are missing"),
    "age_outside_method": ("Возраст вне области методики", "Age is outside the method range"),
    "height_outside_method": ("Рост вне области методики", "Height is outside the method range"),
}


def full_date(value: date, language: Language) -> str:
    """Форматировать календарную DATE без преобразования часового пояса."""
    return (
        value.strftime("%d.%m.%Y")
        if language == "ru"
        else f"{value.day:02d} {MONTHS[value.month - 1]} {value.year}"
    )


def date_range(start: date, end: date, language: Language) -> str:
    """Сохранить обе включённые границы в полном печатном формате."""
    return f"{full_date(start, language)} - {full_date(end, language)}"


def month_label(value: date, language: Language) -> str:
    """Короткая месячная ось сохраняет год, включая многолетние отчёты."""
    return (
        value.strftime("%m.%Y") if language == "ru" else f"{MONTHS[value.month - 1]} {value.year}"
    )


def period_axis_label(value: date, period: Period, language: Language) -> str:
    """Подписать позицию замера числом месяца и сокращением времени суток."""
    return f"{value.day:02d} {PERIOD_AXIS_SUFFIXES[language][period]}"


def compact_period_axis_label(value: date, language: Language) -> str:
    """Подписать общую дату между сокращениями утра и вечера."""
    suffixes = COMPACT_PERIOD_AXIS_SUFFIXES[language]
    return f"{suffixes['am']} {value.day:02d} {suffixes['pm']}"


def snapshot_time(value: datetime, timezone: str, language: Language) -> str:
    """Показать момент снимка с IANA/DST-смещением именно на дату события."""
    local = value.astimezone(ZoneInfo(timezone))
    offset = local.strftime("%z")
    return (
        f"{full_date(local.date(), language)}, {local:%H:%M} "
        f"({timezone}, UTC{offset[:3]}:{offset[3:]})"
    )


def comparison_notes(model: ReportModel) -> list[tuple[str, str | None]]:
    """
    Сгруппировать фактические основания измерений и добавить ссылки из снимка.

    Счётчики нужны только при нескольких основаниях. Каталог методов не
    доказывает использование расчёта: ссылки выводятся по версиям измерений.
    Ссылку на архивный исполняемый файл заменяем текстовым источником при печати.
    """
    en = model.parameters.language == "en"
    groups: Counter[tuple[str | None, str | None, str | None, str | None]] = Counter()
    values = (
        (model.comparison,)
        if model.comparison is not None
        else (entry.comparison for entry in model.calculated.entries)
    )
    for comparison in values:
        display = comparison.basis_display if model.format_version == ACTIVE_BASIS_FORMAT else None
        if comparison.unavailable:
            groups[None, comparison.unavailable, None, None] += 1
        else:
            groups[comparison.mode, None, comparison.method_version, display] += 1
    result: list[tuple[str, str | None]] = []
    used = set()
    for (mode, reason, method, display), count in groups.items():
        if reason:
            description = REASONS[reason][en]
        elif mode == "personal":
            description = (
                "Personal best PEF supplied by the user"
                if en
                else "Лучшая личная ПСВ, заданная пользователем"
            )
        elif mode is None:
            description = "No comparison" if en else "Без сравнения"
        else:
            if method == NUNN_GREGG_EU_METHOD_ID:
                description = (
                    "Predicted PEF using Nunn-Gregg (1989), converted from Wright to EU"
                    if en
                    else "Расчётная ПСВ по Nunn-Gregg (1989) с переводом шкалы Wright в EU"
                )
            else:
                description = "Predicted PEF" if en else "Расчётная ПСВ"
            if method:
                used.add(method)
        if display:
            description += f" - {display} {'L/min' if en else 'л/мин'}"
        if len(groups) > 1:
            description += f" · {'Measurements' if en else 'Измерений'} - {count}"
        result.append((description + ".", None))
    sources = dict.fromkeys(
        source
        for info in model.calculated.methods
        if info.id in used
        for source in info.sources
        if source.startswith("https://")
    )
    for source in sources:
        if source == NUNN_GREGG_STUDY:
            title = "Nunn-Gregg study" if en else "Исследование Nunn-Gregg"
        elif source == MINI_WRIGHT_CHART:
            title = "Mini-Wright chart" if en else "Таблица Mini-Wright"
        elif source in {WRIGHT_EU_CONVERSION, WRIGHT_EU_CONVERSION_REFERENCE}:
            title = "Wright → EU scale conversion" if en else "Перевод шкалы Wright → EU"
            source = WRIGHT_EU_CONVERSION_REFERENCE
        else:
            title = "Source" if en else "Источник"
        result.append((title, source))
    return result


def chart_legend(
    detail: Detail,
    appearance: ReportAppearance,
    language: Language,
    *,
    period_line_style: PeriodLineStyle = DEFAULT_PERIOD_LINE_STYLE,
    compact_period_labels: bool = False,
) -> str:
    """Объяснить только нарисованную группировку/маркеры данного графика."""
    en = language == "en"
    if detail == "periods" and appearance == "lines" and period_line_style == "alternating":
        suffixes = (
            COMPACT_PERIOD_AXIS_SUFFIXES if compact_period_labels else PERIOD_AXIS_SUFFIXES
        )[language]
        am, pm = suffixes["am"], suffixes["pm"]
        return (
            f"{am} - morning, {pm} - evening. The line breaks only on days with no measurements. "
            "Grey: no comparison."
            if en
            else f"{am} - утро, {pm} - вечер. Линия прерывается только в дни без измерений. "
            "Серый: без сравнения."
        )
    if detail == "periods":
        text = (
            (
                (
                    "Morning: solid outline. Evening: dashed outline. "
                    "One date per morning/evening group."
                )
                if appearance == "bars"
                else (
                    "Morning: circle and solid line. Evening: square and dashed line. "
                    "One date per group."
                )
            )
            if en
            else (
                "Утро: сплошной контур. Вечер: пунктирный. Одна дата под группой утро/вечер."
                if appearance == "bars"
                else "Утро: круг, сплошная линия. Вечер: квадрат, пунктир. Одна дата под группой."
            )
        )
    elif detail == "days":
        text = (
            (
                (
                    "The bar height shows the mean PEF for the day. "
                    "The lower part shows the morning measurement's colour, "
                    "the upper part the evening measurement's colour. "
                    "If the day has only one measurement, the bar is narrower."
                )
                if appearance == "bars"
                else "Height is the daily average PEF. Morning colour is on the left, "
                "evening on the right. A white half with a dash marks a missing reading."
            )
            if en
            else (
                "Высота столбца показывает среднюю ПСВ за день. "
                "Цвет нижней части соответствует утреннему замеру, верхней - вечернему. "
                "Если за день есть только один замер, столбец более узкий."
                if appearance == "bars"
                else "Высота - средняя ПСВ дня. В круге слева цвет утра, справа - вечера. "
                "Белая половина с чертой - пропуск."
            )
        )
    else:
        text = (
            (
                "Monthly mean; coloured shares of source measurements."
                if appearance == "bars"
                else "Monthly mean line. The strips show zone shares of recorded measurements."
            )
            if en
            else (
                "Среднее месяца; цветные доли исходных измерений."
                if appearance == "bars"
                else "Линия средних месяца. Полоски под месяцами показывают доли зон измерений."
            )
        )
    if detail == "periods" and appearance == "lines":
        return text + (" Grey: no comparison." if en else " Серый: без сравнения.")
    if detail == "days" and appearance == "bars":
        return text + (
            " Hatching indicates no comparison."
            if en
            else " Штриховка означает отсутствие сравнения."
        )
    return text + (" Hatching: no comparison." if en else " Штриховка: без сравнения.")
