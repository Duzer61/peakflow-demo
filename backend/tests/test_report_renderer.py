import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from test_report_model import sample_model

from peakflow.reports.renderer import render


@pytest.mark.parametrize("language", ["ru", "en"])
@pytest.mark.parametrize("include_comments", [True, False])
def test_source_zone_name_fits_without_breaking_the_word(
    tmp_path: Path, language: str, include_comments: bool
) -> None:
    from peakflow.calculations.comparison import active_basis
    from peakflow.calculations.summaries import calculate
    from peakflow.calculations.zones import active_zone_band
    from peakflow.reports.model import prepare

    base = sample_model(language, include_comments=include_comments)
    result = base.calculated
    basis = active_basis(result.today, "personal", None, None, None, 500)
    calculated = calculate(
        [entry.measurement for entry in result.entries],
        basis,
        result.start,
        result.end,
        result.today,
        "days",
    )
    model = prepare(
        base.parameters.model_copy(update={"detail": calculated.detail}),
        base.prepared_at,
        base.context.model_copy(update={"basis_id": basis.identity}),
        basis,
        calculated,
        (active_zone_band(result.start, result.end, basis),),
    )
    output = tmp_path / "source-zone.pdf"
    render(model, output)
    body = subprocess.check_output(["pdftotext", "-layout", str(output), "-"], text=True)
    zone = "Зелёная" if language == "ru" else "Green"
    assert any(line.strip() == zone for line in body.splitlines())


@pytest.mark.parametrize("language", ["ru", "en"])
@pytest.mark.parametrize("appearance", ["lines", "bars"])
def test_report_contains_full_literal_source_and_comments(
    tmp_path: Path, language: str, appearance: str
) -> None:
    output = tmp_path / "report.pdf"
    base = sample_model(language, "Literal <b>& русский\n" + "ж" * 200 + " END")
    model = base.model_copy(
        update={"parameters": base.parameters.model_copy(update={"appearance": appearance})}
    )
    render(model, output)
    assert output.read_bytes().startswith(b"%PDF-")
    text = subprocess.check_output(["pdftotext", "-layout", str(output), "-"], text=True)
    brand = "ПикДневник" if language == "ru" else "PikDnevnik"
    assert f"{brand} |" in text
    info = subprocess.check_output(["pdfinfo", str(output)], text=True)
    metadata = dict(line.split(":", 1) for line in info.splitlines() if ":" in line)
    assert all(metadata[field].strip() == brand for field in ("Title", "Author", "Creator"))
    assert "Literal <b>& русский" in text
    assert "END" in text
    assert "460" in text
    summary = (
        "Полных дней - 0 · Средняя ПСВ (л/мин) · Утро - 460 · Вечер - -"
        if language == "ru"
        else "Complete days - 0 · Average PEF (L/min) · Morning - 460 · Evening - -"
    )
    assert any(summary in line for line in text.splitlines())
    assert not {"Линейная", "Столбчатая", "Line chart", "Bar chart"}.intersection(
        line.strip() for line in text.splitlines()
    )
    assert "[1]" in text
    assert ("01.10.2026" if language == "ru" else "01 Oct 2026") in text


@pytest.mark.parametrize(
    ("line_style", "end_day"), [("alternating", 20), ("alternating", 22), ("separate", 22)]
)
def test_period_report_keeps_labels_and_legend_in_the_selected_style(
    tmp_path: Path, line_style: str, end_day: int
) -> None:
    from dataclasses import replace
    from datetime import date
    from uuid import UUID

    from peakflow.calculations.summaries import calculate
    from peakflow.calculations.zones import zone_bands
    from peakflow.reports import chart_style
    from peakflow.reports.model import prepare

    base = sample_model("en", include_comments=False)
    assert base.settings is not None
    start, end = date(2026, 10, 7), date(2026, 10, end_day)
    interval = base.parameters.range.model_copy(update={"start": start, "end": end})
    measurement = base.calculated.entries[0].measurement
    readings = [replace(measurement, date=start), replace(measurement, date=end, id=UUID(int=2))]
    calculated = calculate(readings, base.settings, start, end, end, "periods")
    model = prepare(
        base.parameters.model_copy(update={"range": interval, "detail": calculated.detail}),
        base.prepared_at,
        base.context.model_copy(update={"range": interval, "measurements_revision": len(readings)}),
        base.settings,
        calculated,
        zone_bands(start, end, end, base.settings),
    )
    output = tmp_path / "periods.pdf"
    with patch.object(chart_style, "DEFAULT_PERIOD_LINE_STYLE", line_style):
        render(model, output)
    body = subprocess.check_output(["pdftotext", "-layout", str(output), "-"], text=True)
    if line_style == "alternating" and end_day == 20:
        chart_pages = [page for page in body.split("\f") if "A - morning" in page]
        assert len(chart_pages) == 1
        assert "A 07 P" in chart_pages[0] and "A 20 P" in chart_pages[0]
        assert "The line breaks only on days with no measurements." in chart_pages[0]
    elif line_style == "alternating":
        chart_pages = [page for page in body.split("\f") if "AM - morning" in page]
        assert len(chart_pages) == 2
        assert "07 AM" in chart_pages[0] and "14 PM" in chart_pages[0]
        assert "15 AM" in chart_pages[1] and "22 PM" in chart_pages[1]
    else:
        assert body.count("Morning: circle and solid line.") == 1
        assert "07 AM" not in body and "22 PM" not in body


@pytest.mark.parametrize(
    ("appearance", "reading", "personal_best", "lower_tick"),
    [
        ("lines", 560, 600, "100"),
        ("lines", 270, 600, "0"),
        ("lines", 560, None, "0"),
        ("bars", 560, 600, "0"),
    ],
)
def test_pdf_lifts_baseline_only_for_lines_with_an_empty_red_zone(
    appearance: str, reading: int, personal_best: int | None, lower_tick: str
) -> None:
    from dataclasses import replace
    from io import BytesIO

    from reportlab.pdfgen.canvas import Canvas

    from peakflow.calculations.models import History, Settings
    from peakflow.calculations.summaries import calculate
    from peakflow.calculations.zones import zone_bands
    from peakflow.reports.chart import Chart
    from peakflow.reports.model import prepare
    from peakflow.reports.renderer import ReportLayout

    base = sample_model()
    day = base.parameters.range.start
    settings = Settings(personal=History(personal_best), mode=History("personal"))
    source = replace(base.calculated.entries[0].measurement, pef=reading)
    result = calculate([source], settings, day, day, day, "days")
    model = prepare(
        base.parameters.model_copy(update={"appearance": appearance}),
        base.prepared_at,
        base.context,
        settings,
        result,
        zone_bands(day, day, day, settings),
    )
    chart = next(item for item in ReportLayout(model).charts() if isinstance(item, Chart))
    canvas = Canvas(BytesIO())
    with patch.object(canvas, "drawRightString", wraps=canvas.drawRightString) as labels:
        chart.drawOn(canvas, 0, 0)
    assert labels.call_args_list[0].args[2] == lower_tick


@pytest.mark.parametrize("language", ["ru", "en"])
def test_bar_report_uses_one_rounded_scale_across_segments(tmp_path: Path, language: str) -> None:
    from dataclasses import replace
    from datetime import timedelta
    from uuid import UUID

    from peakflow.calculations.summaries import calculate
    from peakflow.calculations.zones import zone_bands
    from peakflow.reports.model import prepare

    base = sample_model(language, include_comments=False)
    assert base.settings is not None
    start = base.parameters.range.start
    end = start + timedelta(days=39)
    interval = base.parameters.range.model_copy(update={"end": end})
    measurement = base.calculated.entries[0].measurement
    readings = [
        replace(measurement, date=start, pef=560),
        replace(measurement, date=end, pef=310, id=UUID(int=2)),
    ]
    calculated = calculate(readings, base.settings, start, end, end, "days")
    model = prepare(
        base.parameters.model_copy(
            update={"range": interval, "detail": "days", "appearance": "bars"}
        ),
        base.prepared_at,
        base.context.model_copy(update={"range": interval, "measurements_revision": len(readings)}),
        base.settings,
        calculated,
        zone_bands(start, end, end, base.settings),
    )
    output = tmp_path / f"bars-{language}.pdf"
    render(model, output)
    body = subprocess.check_output(["pdftotext", "-layout", str(output), "-"], text=True)
    legend = "Высота столбца" if language == "ru" else "The bar height"
    pages = [page for page in body.split("\f") if legend in page]
    assert len(pages) == 2
    for page in pages:
        assert [line.strip() for line in page.splitlines() if line.strip().isdecimal()] == [
            "700",
            "600",
            "500",
            "400",
            "300",
            "200",
            "100",
            "0",
        ]


def test_story_prepares_content_only_when_consumed() -> None:
    from collections.abc import Iterator

    from peakflow.reports.renderer import ReportLayout

    layout = ReportLayout(sample_model())
    with patch.object(layout, "table", wraps=layout.table) as table:
        story = layout.story()
        assert table.call_count == 0
        first = next(story)
        assert first is not None
        assert table.call_count == 0
        list(story)
        assert table.call_count > 0
    # Итератор нужен именно для ограничения живых Paragraph/LongTable,
    # а не только для деления уже созданного списка на маленькие таблицы.
    assert isinstance(story, Iterator)


@pytest.mark.parametrize("language", ["ru", "en"])
def test_split_comment_keeps_all_lines_and_repeats_identity(tmp_path: Path, language: str) -> None:
    output = tmp_path / "multiline.pdf"
    comment = "START\n" + "Я\n" * 240 + "END"
    model = sample_model(language, comment)
    render(model, output)
    text = subprocess.check_output(["pdftotext", "-layout", str(output), "-"], text=True)
    assert text.count("START") == 1
    assert text.count("END") == 1
    assert text.count("Я") == 240
    continuation = "(продолжение)" if language == "ru" else "(continued)"
    pages = text.split("\f")
    # Страницы продолжения должны однозначно относиться к тому же измерению.
    for page in pages:
        if "Я" in page:
            assert "[1]" in page
            assert ("01.10.2026" if language == "ru" else "01 Oct 2026") in page
            if "START" in page:
                assert continuation not in page
            else:
                assert continuation in page


@pytest.mark.parametrize(
    ("language", "notice"),
    [("ru", "Отчёт сформирован без комментариев"), ("en", "Comments excluded from this report")],
)
def test_disabled_comments_have_notice_without_text_or_references(
    tmp_path: Path, language: str, notice: str
) -> None:
    output = tmp_path / "no-comments.pdf"
    model = sample_model(language, "MUST_NOT_APPEAR", include_comments=False)
    render(model, output)
    text = subprocess.check_output(["pdftotext", "-layout", str(output), "-"], text=True)
    assert notice in text
    assert "None" not in text
    assert "MUST_NOT_APPEAR" not in text
    assert "[1]" not in text
    assert "460" in text
    assert ("01.10.2026" if language == "ru" else "01 Oct 2026") in text


@pytest.mark.parametrize(
    ("language", "continuation"), [("ru", "(продолжение)"), ("en", "(continued)")]
)
def test_short_comment_is_not_marked_as_continuation(
    tmp_path: Path, language: str, continuation: str
) -> None:
    output = tmp_path / "short-comment.pdf"
    render(sample_model(language, "Z"), output)
    text = subprocess.check_output(["pdftotext", "-layout", str(output), "-"], text=True)
    assert "[1]" in text
    assert continuation not in text


@pytest.mark.parametrize(
    ("language", "continuation"), [("ru", "(продолжение)"), ("en", "(continued)")]
)
def test_new_comment_after_split_starts_without_continuation(
    tmp_path: Path, language: str, continuation: str
) -> None:
    from dataclasses import replace
    from uuid import UUID

    from peakflow.calculations.summaries import calculate
    from peakflow.reports.model import prepare

    base = sample_model(language, "START\n" + "Я\n" * 240 + "END")
    assert base.settings is not None
    first = base.calculated.entries[0].measurement
    second = replace(first, id=UUID(int=2), period="pm", comment="SECOND")
    result = calculate(
        [first, second],
        base.settings,
        base.calculated.start,
        base.calculated.end,
        base.calculated.today,
        "days",
    )
    model = prepare(
        base.parameters, base.prepared_at, base.context, base.settings, result, base.bands
    )
    output = tmp_path / "two-comments.pdf"
    render(model, output)
    text = subprocess.check_output(["pdftotext", "-layout", str(output), "-"], text=True)
    headers = [
        line
        for line in text.splitlines()
        if "[2]" in line and ("01.10.2026" if language == "ru" else "01 Oct 2026") in line
    ]
    assert headers
    assert all(continuation not in line for line in headers)
    assert text.count("START") == text.count("END") == text.count("SECOND") == 1
    assert text.count("Я") == 240


@pytest.mark.parametrize(
    ("language", "continuation"), [("ru", "(продолжение)"), ("en", "(continued)")]
)
@pytest.mark.parametrize("occupied_height", [270, 280, 285, 290])
def test_short_comment_near_page_end_moves_with_its_header(
    tmp_path: Path, language: str, continuation: str, occupied_height: int
) -> None:
    from reportlab.platypus import SimpleDocTemplate, Spacer

    from peakflow.reports.renderer import ReportLayout

    layout = ReportLayout(sample_model(language))
    title = "[1] 2026-10-01"
    table = layout.comment(title, "SHORT_ONE")
    output = tmp_path / "boundary.pdf"
    document = SimpleDocTemplate(
        str(output),
        pagesize=(650, 400),
        topMargin=30,
        bottomMargin=30,
        leftMargin=48,
        rightMargin=48,
    )
    document.build([Spacer(1, occupied_height), table])
    text = subprocess.check_output(["pdftotext", "-layout", str(output), "-"], text=True)
    assert text.count(title) == 1
    assert continuation not in text
    assert text.count("SHORT_ONE") == 1
    for page in text.split("\f"):
        if title in page:
            assert "SHORT_ONE" in page


def test_literal_indentation_is_preserved_by_paragraph() -> None:
    from peakflow.reports.typography import Typography

    paragraph = Typography().paragraph("  INDENT    MIDDLE")
    assert paragraph.getPlainText().replace("\u00a0", " ") == "  INDENT    MIDDLE"


@pytest.mark.parametrize("language,day", [("ru", "01.10.2026"), ("en", "01 Oct 2026")])
def test_local_dates_snapshot_and_actual_method_sources(
    tmp_path: Path, language: str, day: str
) -> None:
    output = tmp_path / "localized.pdf"
    render(sample_model(language), output)
    text = subprocess.check_output(["pdftotext", "-layout", str(output), "-"], text=True)
    assert day in text
    assert "03:00 (Europe/Moscow, UTC+03:00)" in text
    assert ("Комментарий" if language == "ru" else "Comment") in text
    assert "Nunn" not in text
    assert "10.1136" not in text
    assert (
        "Сравнение не настроено" if language == "ru" else "Comparison is not configured"
    ) in text


def test_snapshot_timezone_uses_offset_at_event_not_render_date() -> None:
    from datetime import UTC, datetime

    from peakflow.reports.presentation import snapshot_time

    assert snapshot_time(datetime(2026, 7, 1, 12, 34, tzinfo=UTC), "Europe/Berlin", "en") == (
        "01 Jul 2026, 14:34 (Europe/Berlin, UTC+02:00)"
    )
    assert snapshot_time(datetime(2026, 1, 1, 12, 34, tzinfo=UTC), "Europe/Berlin", "ru") == (
        "01.01.2026, 13:34 (Europe/Berlin, UTC+01:00)"
    )


def test_actual_mixed_comparisons_have_sources_only_when_used(tmp_path: Path) -> None:
    from datetime import date

    from peakflow.calculations.models import Change, History, Measurement, Mode, Settings
    from peakflow.calculations.summaries import calculate

    base = sample_model()
    assert base.settings is not None
    start, end = date(2026, 10, 1), date(2026, 10, 3)
    settings = Settings(
        birth_date=date(1980, 1, 1),
        sex="male",
        height=History(175),
        personal=History(600),
        mode=History[Mode]("personal", (Change(date(2026, 10, 2), "predicted"),)),
    )
    from uuid import UUID

    values = [
        Measurement(UUID(int=index + 1), day, "am", 460) for index, day in enumerate((start, end))
    ]
    result = calculate(values, settings, start, end, end, "days")
    model = base.model_copy(update={"settings": settings, "calculated": result})
    output = tmp_path / "mixed.pdf"
    render(model, output)
    notes = subprocess.check_output(["pdftotext", "-layout", str(output), "-"], text=True)
    assert "Лучшая личная ПСВ" in notes and "Nunn-Gregg (1989)" in notes
    assert notes.count("· Измерений - 1") == 2
    assert "Исследование Nunn-Gregg" in notes
    assert "doi.org" not in notes and "Действует в проекте" not in notes
    assert "Версия расчётов" not in notes
    links = subprocess.check_output(["pdfinfo", "-url", str(output)], text=True)
    assert "https://doi.org/10.1136/bmj.298.6680.1068" in links
    assert "https://era.ed.ac.uk/" in links
    assert ".exe" not in links.lower()
    # Каталог присутствует и при личной основе, но не выдаётся за использованную формулу.
    personal = base.model_copy(
        update={
            "settings": settings,
            "calculated": calculate(values[:1], settings, start, end, end, "days"),
        }
    )
    render(personal, output)
    notes = subprocess.check_output(["pdftotext", "-layout", str(output), "-"], text=True)
    assert "Лучшая личная ПСВ" in notes and "Nunn" not in notes
    assert "· Измерений - 1" not in notes

    predicted = base.model_copy(
        update={
            "settings": settings,
            "calculated": calculate(values[1:], settings, start, end, end, "days"),
        }
    )
    render(predicted, output)
    notes = subprocess.check_output(["pdftotext", "-layout", str(output), "-"], text=True)
    assert "Исследование Nunn-Gregg" in notes and "Лучшая личная ПСВ" not in notes
    assert "· Измерений - 1" not in notes


@pytest.mark.parametrize("language", ["ru", "en"])
def test_month_line_keeps_zone_strip_without_mean_and_month_table(
    tmp_path: Path, language: str
) -> None:
    from datetime import date

    from peakflow.calculations.summaries import calculate
    from peakflow.reports.chart import Chart

    base = sample_model(language)
    assert base.settings is not None
    start, end = date(2026, 10, 1), date(2026, 11, 30)
    measurement = base.calculated.entries[0].measurement
    calculated = calculate([measurement], base.settings, start, end, end, "months")
    assert all(point.mean.value is None for point in calculated.points)
    model = base.model_copy(update={"calculated": calculated})
    output = tmp_path / "month.pdf"
    with patch.object(Chart, "patterned", autospec=True) as patterned:
        render(model, output)
    patterned.assert_called_once()
    assert patterned.call_args.args[-1] is None
    render(model, output)
    body = subprocess.check_output(["pdftotext", "-layout", str(output), "-"], text=True)
    assert "100%" in body
    assert ("Недостаточно" if language == "ru" else "Insufficient") in body
    assert ("Средняя ПСВ (л/мин)" if language == "ru" else "Average PEF (L/min)") in body


def test_comment_reference_is_an_internal_pdf_link(tmp_path: Path) -> None:
    output = tmp_path / "linked.pdf"
    render(sample_model(), output)
    assert b"/Subtype /Link" in output.read_bytes()
    assert b"/Dest" in output.read_bytes()


def test_empty_chart_segments_are_skipped_but_all_months_remain() -> None:
    from dataclasses import replace
    from datetime import date

    from reportlab.platypus import LongTable, PageBreak

    from peakflow.calculations.comparison import active_basis
    from peakflow.calculations.summaries import calculate
    from peakflow.reports.chart import Chart
    from peakflow.reports.renderer import ReportLayout

    start, end = date(2021, 1, 1), date(2025, 12, 31)
    base = sample_model()
    measurement = base.calculated.entries[0].measurement
    values = [
        replace(measurement, date=date(2022, 2, 1)),
        replace(measurement, id=type(measurement.id)(int=2), date=date(2024, 2, 1)),
    ]
    basis = active_basis(end, "personal", None, None, None, 600)
    result = calculate(values, basis, start, end, end, "months")
    items = ReportLayout(base.model_copy(update={"calculated": result})).charts()
    charts = [item for item in items if isinstance(item, Chart)]
    assert [chart.points[0].start.year for chart in charts] == [2022, 2024]
    assert all(len(chart.points) == 12 for chart in charts)
    assert all(not any(point.mean.value for point in chart.points) for chart in charts)
    assert sum(isinstance(item, LongTable) for item in items) == 5
    assert sum(isinstance(item, PageBreak) for item in items) == 1


def test_comment_just_above_frame_height_splits_without_losing_lines(tmp_path: Path) -> None:
    from reportlab.platypus import PageBreak

    from peakflow.reports.renderer import ReportLayout

    model = sample_model()
    layout = ReportLayout(model)
    lines = [f"L{index:02}" for index in range(54)]
    output = tmp_path / "almost-one-page.pdf"
    story = iter(
        [
            layout.type.paragraph("Start"),
            PageBreak(),
            layout.comment("Synthetic heading", "\n".join(lines)),
        ]
    )
    with patch.object(ReportLayout, "story", return_value=story):
        render(model, output)
    body = subprocess.check_output(["pdftotext", "-layout", str(output), "-"], text=True)
    assert [line for line in body.split() if line in lines] == lines
    assert body.count("(продолжение)") == 1
