"""Контракт геометрии PDF-графика на готовых точках, без пересчёта ПСВ."""

from dataclasses import replace
from datetime import date
from io import BytesIO
from unittest.mock import Mock, patch

import pytest
from reportlab.pdfgen.canvas import Canvas

from peakflow.calculations.models import Comparison, Period
from peakflow.calculations.results import Coverage, Mean, Point, Sample, Share, ZoneCounts
from peakflow.calculations.zones import ZoneBand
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


def sloped_segments(line: Mock) -> list[tuple[float, ...]]:
    """Выделить линии между замерами с разными значениями среди линий сетки."""
    return [
        call.args
        for call in line.call_args_list
        if call.args[0] != call.args[2] and call.args[1] != call.args[3]
    ]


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
    # После пропуска соединяются только последние дни.
    assert sloped_segments(line) == [(261.125, 35 + 600 / 700 * 216, 350.375, 35 + 500 / 700 * 216)]


@pytest.mark.parametrize("minimum", [0, 100])
def test_line_scale_rounds_ticks_up_and_keeps_the_red_boundary_at_its_value(minimum: int) -> None:
    point = chart_point(1, 560)
    band = ZoneBand(point.start, point.end, 300, 480, None)
    canvas = chart_canvas()
    with (
        patch.object(canvas, "drawRightString", wraps=canvas.drawRightString) as labels,
        patch.object(canvas, "rect", wraps=canvas.rect) as rect,
    ):
        Chart([point], "days", 616, 400, bands=(band,), minimum=minimum).drawOn(canvas, 0, 0)
    assert [call.args[2] for call in labels.call_args_list] == [
        str(value) for value in range(minimum, 701, 100)
    ]
    assert rect.call_args_list[0].args[3] == pytest.approx(216 * (300 - minimum) / (700 - minimum))


@pytest.mark.parametrize(("language", "suffixes"), [("ru", ("У", "В")), ("en", ("AM", "PM"))])
def test_period_line_uses_equal_slots_and_breaks_only_at_empty_day(
    language: Language, suffixes: tuple[str, str]
) -> None:
    points = [
        chart_point(1, 400, "am"),
        chart_point(1, 450, "pm"),
        chart_point(2, None, "am"),
        chart_point(2, 460, "pm"),
        chart_point(3, 500, "am"),
        chart_point(3, None, "pm"),
        chart_point(4, None, "am"),
        chart_point(4, 440, "pm"),
        chart_point(5, None, "am"),
        chart_point(5, None, "pm"),
        chart_point(6, 480, "am"),
        chart_point(6, 470, "pm"),
    ]
    canvas = chart_canvas()
    with (
        patch.object(canvas, "line", wraps=canvas.line) as line,
        patch.object(canvas, "circle", wraps=canvas.circle) as circle,
        patch.object(canvas, "drawCentredString", wraps=canvas.drawCentredString) as text,
        patch.object(canvas, "setDash", wraps=canvas.setDash) as dash,
    ):
        Chart(points, "periods", 700, 400, language=language).drawOn(canvas, 0, 0)
    markers = [call.args[:2] for call in circle.call_args_list]
    assert [x for x, _ in markers] == pytest.approx(
        [52.875, 82.625, 142.125, 171.875, 261.125, 350.375, 380.125]
    )
    assert sloped_segments(line) == [
        (*markers[0], *markers[1]),
        (*markers[1], *markers[2]),
        (*markers[2], *markers[3]),
        (*markers[3], *markers[4]),
        (*markers[5], *markers[6]),
    ]
    assert all(not call.args for call in dash.call_args_list)
    assert [call.args[2] for call in text.call_args_list] == [
        f"{day:02d} {suffix}" for day in range(1, 7) for suffix in suffixes
    ]
    label_x = [call.args[0] for call in text.call_args_list]
    assert label_x == pytest.approx([52.875 + index * 29.75 for index in range(12)])
    assert [call.args[0] for call in line.call_args_list if call.args[0] == call.args[2]] == label_x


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
    assert sloped_segments(line) == [
        (104, 35 + 450 / 700 * 216, 223, 35 + 460 / 700 * 216),
        (223, 35 + 460 / 700 * 216, 342, 35 + 470 / 700 * 216),
    ]
    assert [call.args[2] for call in text.call_args_list] == ["01", "02", "03"]
    assert circle.call_count == 2
    assert rect.call_count == 3


def test_period_bars_keep_width_and_position_when_other_reading_is_missing() -> None:
    points = [
        chart_point(1, 400, "am"),
        chart_point(1, 450, "pm"),
        chart_point(2, 420, "am"),
        chart_point(2, None, "pm"),
        chart_point(3, None, "am"),
        chart_point(3, 470, "pm"),
    ]
    canvas = chart_canvas()
    with (
        patch.object(canvas, "rect", wraps=canvas.rect) as rect,
        patch.object(canvas, "drawCentredString", wraps=canvas.drawCentredString) as text,
    ):
        Chart(points, "periods", 700, 400, "bars").drawOn(canvas, 0, 0)

    outlines = [call.args for call in rect.call_args_list if call.kwargs["stroke"]]
    assert len(outlines) == 4
    assert [bar[2] for bar in outlines] == [11] * 4
    first_day, second_day, third_day = [call.args[0] for call in text.call_args_list]
    assert outlines[2][0] - second_day == pytest.approx(outlines[0][0] - first_day)
    assert outlines[3][0] - third_day == pytest.approx(outlines[1][0] - first_day)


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
