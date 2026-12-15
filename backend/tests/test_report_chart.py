"""Контракт геометрии PDF-графика на готовых точках, без пересчёта ПСВ."""

from dataclasses import replace
from datetime import date
from io import BytesIO
from unittest.mock import patch

import pytest
from reportlab.pdfgen.canvas import Canvas

from peakflow.calculations.models import Comparison, Period
from peakflow.calculations.results import Coverage, Mean, Point, Sample, Share, ZoneCounts
from peakflow.contract.common import Language
from peakflow.reports.chart import Chart
from peakflow.reports.typography import Typography


def chart_point(day: int, value: int | None, period: Period | None = None) -> Point:
    """Создать готовую точку или пустой слот для проверки координат."""
    sample = Sample(value, Comparison(None, zone="green")) if value is not None else None
    return Point(
        date(2026, 10, day),
        date(2026, 10, day),
        period,
        Mean(value, value),
        Coverage(
            int(value is not None),
            1,
            100 if sample else 0,
            "100%" if sample else "0%",
            bool(sample),
        ),
        ZoneCounts(0, 0, int(sample is not None), 0),
        sample if period != "pm" else None,
        sample if period == "pm" else None,
        (),
    )


def chart_canvas() -> Canvas:
    """Подготовить настоящий PDF-canvas со штатными встроенными шрифтами."""
    Typography()
    return Canvas(BytesIO())


def test_daily_line_breaks_at_missing_mean() -> None:
    points = [
        replace(point, pm=point.am)
        for point in (
            chart_point(index + 1, value) for index, value in enumerate((400, None, 600, 500))
        )
    ]
    canvas = chart_canvas()
    with patch.object(canvas, "line", wraps=canvas.line) as line:
        Chart(points, "days", 700, 400).drawOn(canvas, 0, 0)
    # Первые шесть линий — сетка. После пропуска соединяются только последние дни.
    assert [call.args for call in line.call_args_list[6:]] == [(261.125, 185, 350.375, 160)]


@pytest.mark.parametrize(("language", "suffixes"), [("ru", ("У", "В")), ("en", ("AM", "PM"))])
def test_period_line_uses_equal_slots_and_breaks_at_missing_reading(
    language: Language, suffixes: tuple[str, str]
) -> None:
    points = [
        chart_point(1, 400, "am"),
        chart_point(1, 450, "pm"),
        chart_point(2, None, "am"),
        chart_point(2, 460, "pm"),
        chart_point(3, 500, "am"),
        chart_point(3, 470, "pm"),
    ]
    canvas = chart_canvas()
    with (
        patch.object(canvas, "line", wraps=canvas.line) as line,
        patch.object(canvas, "circle", wraps=canvas.circle) as circle,
        patch.object(canvas, "drawCentredString", wraps=canvas.drawCentredString) as text,
    ):
        Chart(points, "periods", 700, 400, language=language).drawOn(canvas, 0, 0)
    assert [call.args for call in line.call_args_list[6:]] == [
        (67.75, 135, 127.25, 147.5),
        (246.25, 150, 305.75, 160),
        (305.75, 160, 365.25, 152.5),
    ]
    assert [call.args[0] for call in circle.call_args_list] == [
        67.75,
        127.25,
        246.25,
        305.75,
        365.25,
    ]
    assert [call.args[2] for call in text.call_args_list] == [
        f"{day:02d} {suffix}" for day in range(1, 4) for suffix in suffixes
    ]
    assert [call.args[0] for call in text.call_args_list] == [
        67.75,
        127.25,
        186.75,
        246.25,
        305.75,
        365.25,
    ]


def test_daily_line_marker_uses_one_circle_and_preserves_halves() -> None:
    point = chart_point(1, 480)
    yellow = Sample(360, Comparison(None, zone="yellow"))
    canvas = chart_canvas()
    with (
        patch.object(canvas, "circle", wraps=canvas.circle) as circle,
        patch.object(Chart, "patterned", autospec=True, side_effect=Chart.patterned) as patterned,
    ):
        Chart(
            [replace(point, pm=point.am), replace(point, pm=yellow), point], "days", 700, 400
        ).drawOn(canvas, 0, 0)
    assert [call.kwargs["fill"] for call in circle.call_args_list] == [1, 0, 0]
    halves = [call.args[1:] for call in patterned.call_args_list]
    assert [half[-1] for half in halves] == ["green", "yellow", "green"]
    left, right, missing_partner = halves
    assert left[0] + left[2] == pytest.approx(right[0])
    assert left[1:4] == pytest.approx(right[1:4])
    assert missing_partner[2:4] == pytest.approx(left[2:4])


def test_separate_period_lines_keep_old_gaps_labels_and_marker_shapes() -> None:
    points = [
        chart_point(1, 400, "am"),
        chart_point(1, 450, "pm"),
        chart_point(2, None, "am"),
        chart_point(2, 460, "pm"),
        chart_point(3, 500, "am"),
        chart_point(3, 470, "pm"),
    ]
    canvas = chart_canvas()
    with (
        patch.object(canvas, "line", wraps=canvas.line) as line,
        patch.object(canvas, "circle", wraps=canvas.circle) as circle,
        patch.object(canvas, "rect", wraps=canvas.rect) as rect,
        patch.object(canvas, "drawCentredString", wraps=canvas.drawCentredString) as text,
    ):
        Chart(points, "periods", 700, 400, period_line_style="separate").drawOn(canvas, 0, 0)
    assert [call.args for call in line.call_args_list[6:]] == [
        (104, 147.5, 223, 150),
        (223, 150, 342, 152.5),
    ]
    assert [call.args[2] for call in text.call_args_list] == ["01", "02", "03"]
    assert circle.call_count == 2
    assert rect.call_count == 3


@pytest.mark.parametrize("period", ["am", "pm"])
def test_single_daily_bar_has_same_filled_and_outline_bounds(period: Period) -> None:
    canvas = chart_canvas()
    with patch.object(canvas, "rect", wraps=canvas.rect) as rect:
        Chart([chart_point(1, 400, period)], "days", 700, 400, "bars").drawOn(canvas, 0, 0)
    assert [call.args for call in rect.call_args_list] == [(208.5, 35, 16, 100)] * 2
    assert [call.kwargs for call in rect.call_args_list] == [
        {"stroke": 0, "fill": 1},
        {"stroke": 1, "fill": 0},
    ]


@pytest.mark.parametrize("language", ["ru", "en"])
def test_month_line_draws_shares_even_without_mean(language: Language) -> None:
    from dataclasses import replace

    point = replace(
        chart_point(1, None),
        shares=(Share("green", 1, 0.25, "25%"), Share("red", 3, 0.75, "75%")),
        coverage=Coverage(4, 62, 4 / 62 * 100, "<50%", False),
    )
    canvas = chart_canvas()
    with (
        patch.object(canvas, "rect", wraps=canvas.rect) as rect,
        patch.object(canvas, "drawCentredString", wraps=canvas.drawCentredString) as text,
    ):
        Chart([point], "months", 700, 400, language=language).drawOn(canvas, 0, 0)
    assert [call.args for call in rect.call_args_list] == [
        (201.5, -8, 7.5, 7),
        (209, -8, 22.5, 7),
    ]
    labels = [call.args for call in text.call_args_list]
    if language == "en":
        assert labels == [(216.5, 22, "Oct"), (216.5, 12, "2026"), (216.5, 2, "<50%")]
    else:
        assert labels[-1] == (216.5, 6, "<50%")


def test_month_bar_uses_ready_shares_for_full_height() -> None:
    from dataclasses import replace

    point = replace(
        chart_point(1, 400),
        shares=(Share("green", 1, 0.25, "25%"), Share("red", 3, 0.75, "75%")),
    )
    canvas = chart_canvas()
    with patch.object(canvas, "rect", wraps=canvas.rect) as rect:
        Chart([point], "months", 700, 400, "bars").drawOn(canvas, 0, 0)
    assert [call.args for call in rect.call_args_list] == [
        (207.5, 35, 18, 25),
        (207.5, 60, 18, 75),
    ]
