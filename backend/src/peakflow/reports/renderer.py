"""Полный A4-отчёт из сохранённой модели, без Session/engine и пересчёта."""

from collections.abc import Generator, Iterator, Sequence
from html import escape
from math import ceil
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    Flowable,
    LongTable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    TableStyle,
)

from peakflow.branding import BRAND_NAMES
from peakflow.calculations.models import PERIODS_PER_DAY, Entry
from peakflow.calculations.results import Point
from peakflow.calculations.zones import ZoneBand
from peakflow.reports import chart_style, page_style
from peakflow.reports.chart import Chart
from peakflow.reports.comment_heading import CommentHeading
from peakflow.reports.model import ACTIVE_BASIS_FORMAT, LEGACY_HISTORY_FORMAT, ReportModel, segments
from peakflow.reports.presentation import (
    chart_legend,
    comparison_notes,
    date_range,
    full_date,
    snapshot_time,
)
from peakflow.reports.stream import StoryFeed
from peakflow.reports.typography import BODY_FONT_NAME, MUTED_TEXT_COLOR, Typography

# Ограничиваем число строк данных в LongTable для потребления памяти.
RAW_ROWS_PER_TABLE = 100
WIDTH = page_style.PAGE_CONTENT_WIDTH_PT

LABELS = {
    "ru": {
        "title": "Дневник пикфлоуметрии",
        "snapshot": "Данные зафиксированы",
        "summary": "Сводка",
        "green": "Зелёная",
        "yellow": "Жёлтая",
        "red": "Красная",
        "without": "Без сравнения",
        "average": "Средняя ПСВ",
        "maximum": "Максимальная ПСВ",
        "coverage": "Заполненность",
        "complete": "Полных дней",
        "records": "Измерений",
        "comparison": "Сравнение и параметры",
        "raw": "Исходные измерения",
        "comments": "Комментарии",
        "comments_excluded": "Отчёт сформирован без комментариев",
        "date": "Дата",
        "period": "Период",
        "pef": "ПСВ, л/мин",
        "percent": "% основы",
        "symptoms": "Отмеченные симптомы",
        "comment": "Комментарий",
        "am": "Утро",
        "pm": "Вечер",
        "none": "Нет данных / недостаточно заполнения",
        "insufficient": "Недостаточно данных",
        "period_average": "Средняя ПСВ (л/мин)",
        "continued": "продолжение",
        "sources": "Методика и источники",
        "memo": "График не оценивает симптомы. Отчёт не заменяет консультацию врача. "
        "Не меняйте лечение только по цвету графика.",
        "cough": "Кашель",
        "breathlessness": "Одышка",
        "wheezing": "Свистящее дыхание",
        "chest_tightness": "Стеснение в груди",
        "personal": "Личная ПСВ",
        "predicted": "Расчётная ПСВ",
        "height": "Рост, см",
        "mode": "Режим",
        "base": "База (включая раннюю историю)",
        "birth": "Дата рождения",
        "sex": "Пол",
        "male": "Мужской",
        "female": "Женский",
        "empty": "Не задано",
    },
    "en": {
        "title": "Peak flow diary",
        "snapshot": "Data captured",
        "summary": "Summary",
        "green": "Green",
        "yellow": "Yellow",
        "red": "Red",
        "without": "No comparison",
        "average": "Mean PEF",
        "maximum": "Maximum PEF",
        "coverage": "Coverage",
        "complete": "Complete days",
        "records": "Measurements",
        "comparison": "Comparison and settings",
        "raw": "Source measurements",
        "comments": "Comments",
        "comments_excluded": "Comments excluded from this report",
        "date": "Date",
        "period": "Period",
        "pef": "PEF, L/min",
        "percent": "% of basis",
        "symptoms": "Marked symptoms",
        "comment": "Comment",
        "am": "Morning",
        "pm": "Evening",
        "none": "No data / insufficient coverage",
        "insufficient": "Insufficient data",
        "period_average": "Average PEF (L/min)",
        "continued": "continued",
        "sources": "Method and sources",
        "memo": "The chart does not assess symptoms. This report does not replace medical "
        "advice. Do not change treatment based only on chart colours.",
        "cough": "Cough",
        "breathlessness": "Breathlessness",
        "wheezing": "Wheezing",
        "chest_tightness": "Chest tightness",
        "personal": "Personal best PEF",
        "predicted": "Predicted PEF",
        "height": "Height, cm",
        "mode": "Mode",
        "base": "Baseline (including earlier history)",
        "birth": "Date of birth",
        "sex": "Sex",
        "male": "Male",
        "female": "Female",
        "empty": "Not set",
    },
}


class ReportLayout:
    """Владеть стилями, подписями и параметрами одного документа."""

    def __init__(self, model: ReportModel) -> None:
        """Создать локальную вёрстку; модель и обычные тексты не журналировать."""
        self.model = model
        self.type = Typography()
        self.labels = LABELS[model.parameters.language]
        self.period_line_style = chart_style.DEFAULT_PERIOD_LINE_STYLE

    def table(self, rows: Sequence[Sequence[str | Flowable]], widths: list[float]) -> LongTable:
        """Переносить строки и повторять header; шрифт 9/13 pt, padding 7 pt."""
        table = LongTable(
            [
                [self.type.paragraph(cell) if isinstance(cell, str) else cell for cell in row]
                for row in rows
            ],
            colWidths=widths,
            repeatRows=1,
            splitByRow=1,
            splitInRow=1,
            hAlign="LEFT",
        )
        table.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), page_style.TABLE_CELL_PADDING_PT),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), page_style.TABLE_CELL_PADDING_PT),
                    ("LEFTPADDING", (0, 0), (-1, -1), page_style.TABLE_CELL_PADDING_PT),
                    ("RIGHTPADDING", (0, 0), (-1, -1), page_style.TABLE_CELL_PADDING_PT),
                    (
                        "BACKGROUND",
                        (0, 0),
                        (-1, 0),
                        colors.HexColor(page_style.TABLE_HEADER_BACKGROUND),
                    ),
                    (
                        "LINEBELOW",
                        (0, 0),
                        (-1, -1),
                        page_style.TABLE_RULE_WIDTH_PT,
                        colors.HexColor(page_style.TABLE_RULE_COLOR),
                    ),
                ]
            )
        )
        return table

    def comment(self, title: str, value: str, marker: int | None = None) -> LongTable:
        """
        Создать переносимый комментарий с подписью начала/продолжения.

        Короткий комментарий переносится целиком, без продолжения из одного
        отступа. Для длинного ReportLab считает подпись отдельно, а минимум
        splitInRow применяется к обеим частям строки тела.
        """
        heading = CommentHeading(
            Paragraph(
                (f'<a name="comment-{marker}"/>' if marker is not None else "")
                + self.type.markup(title),
                self.type.body,
            ),
            self.type.paragraph(f"{title} ({self.labels['continued']})"),
        )
        table = self.table([[heading], [value]], [WIDTH])
        _, height = table.wrap(WIDTH, page_style.FRAME_CONTENT_HEIGHT_PT)
        # Помещающийся на полном листе комментарий переносим целиком, включая
        # нижний padding: даже его отрыв мог создать ложное «продолжение».
        table.splitInRow = (
            0
            if height <= page_style.FRAME_CONTENT_HEIGHT_PT
            else ceil(self.type.body.leading + page_style.TABLE_CELL_PADDING_PT)
        )
        return table

    def footer(self, canvas: Canvas, doc: SimpleDocTemplate) -> None:
        """Повторить диапазон и страницу без имени/комментариев в метаданных PDF."""
        canvas.saveState()
        canvas.setFont(BODY_FONT_NAME, page_style.FOOTER_FONT_SIZE_PT)
        canvas.setFillColor(colors.HexColor(MUTED_TEXT_COLOR))
        period = self.model.parameters.range
        language = self.model.parameters.language
        canvas.drawString(
            page_style.PAGE_SIDE_MARGIN_PT,
            page_style.FOOTER_BASELINE_PT,
            f"{BRAND_NAMES[language]} | {date_range(period.start, period.end, language)}",
        )
        canvas.drawRightString(
            A4[0] - page_style.PAGE_SIDE_MARGIN_PT, page_style.FOOTER_BASELINE_PT, str(doc.page)
        )
        canvas.restoreState()

    def charts(self) -> list[Flowable]:
        """Собрать сегменты с общей шкалой, сохраняя все месяцы в таблицах."""
        result: list[Flowable] = []
        minimum, maximum, bands = self._chart_scale()
        has_chart = False
        for points in self._chart_segments():
            # Месяц без средней точки всё ещё имеет измерения и полоску долей.
            if any(point.coverage.count for point in points):
                if has_chart:
                    result.append(PageBreak())
                has_chart = True
                result.extend(self._chart_segment(points, minimum, maximum, bands))
            if self.model.calculated.detail == "months":
                result.append(self._month_table(points))
        return result

    def _chart_scale(self) -> tuple[int, float, tuple[ZoneBand, ...]]:
        """Выбрать шкалу всего отчёта и фон, совместимый с форматом снимка."""
        calculated = self.model.calculated
        # Геометрия использует готовые значения; не выводим зоны из пикселей.
        maximum: float = max(
            (e.measurement.pef for e in calculated.entries), default=chart_style.EMPTY_SCALE_MAX_PEF
        )
        bands = self.model.bands
        if self.model.format_version == LEGACY_HISTORY_FORMAT and calculated.detail == "months":
            bands = ()
        if (
            self.model.format_version == ACTIVE_BASIS_FORMAT
            and self.model.parameters.appearance == "lines"
        ):
            maximum = max(maximum, max((band.green_lower or 0 for band in bands), default=0))
        trimmed_bottom = chart_style.LINE_SCALE_TRIMMED_BOTTOM_PEF
        trim_empty_red = (
            self.model.parameters.appearance == "lines"
            and bool(calculated.entries)
            and calculated.statistics.counts.red == 0
            and all(entry.measurement.pef >= trimmed_bottom for entry in calculated.entries)
            and any(
                band.red_upper is not None
                and band.green_lower is not None
                and band.red_upper > trimmed_bottom
                for band in bands
            )
        )
        minimum = trimmed_bottom if trim_empty_red else 0
        return minimum, maximum * chart_style.SCALE_HEADROOM_FACTOR, bands

    def _chart_segments(self) -> Iterator[tuple[Point, ...]]:
        """Разбить диапазон на равные сегменты, сохраняя пары AM/PM."""
        calculated = self.model.calculated
        groups: tuple[tuple[Point, ...], ...]
        if calculated.detail == "periods":
            groups = tuple(
                calculated.points[i : i + PERIODS_PER_DAY]
                for i in range(0, len(calculated.points), PERIODS_PER_DAY)
            )
        else:
            groups = tuple((point,) for point in calculated.points)
        limit = chart_style.DAY_GROUPS_PER_SEGMENT
        if calculated.detail == "months":
            limit = chart_style.MONTH_GROUPS_PER_SEGMENT
        elif (
            calculated.detail == "periods"
            and self.model.parameters.appearance == "lines"
            and self.period_line_style == "alternating"
        ):
            limit = chart_style.PERIOD_LINE_GROUPS_PER_SEGMENT
        for part in segments(groups, limit):
            yield tuple(point for group in part for point in group)

    def _chart_segment(
        self, points: tuple[Point, ...], minimum: int, maximum: float, bands: tuple[ZoneBand, ...]
    ) -> list[Flowable]:
        """Сверстать один непустой график с диапазоном, единицей и легендой."""
        detail = self.model.calculated.detail
        chart = Chart(
            points,
            detail,
            maximum,
            WIDTH,
            self.model.parameters.appearance,
            bands,
            self.model.parameters.language,
            minimum=minimum,
            period_line_style=self.period_line_style,
        )
        return [
            self.type.paragraph(
                date_range(points[0].start, points[-1].end, self.model.parameters.language),
                heading=True,
            ),
            self.type.paragraph(self.labels["pef"]),
            chart,
            self.type.paragraph(
                chart_legend(
                    detail,
                    self.model.parameters.appearance,
                    self.model.parameters.language,
                    period_line_style=self.period_line_style,
                    compact_period_labels=chart.compact_period_labels,
                )
            ),
        ]

    def _month_table(self, points: tuple[Point, ...]) -> LongTable:
        """Показать все месяцы сегмента, включая пустые и без доступного среднего."""
        labels = self.labels
        rows: list[list[str]] = [
            [
                labels["date"],
                labels["average"],
                labels["coverage"],
                labels["red"],
                labels["yellow"],
                labels["green"],
                labels["without"],
            ]
        ]
        for point in points:
            shares = {share.zone: share.display for share in point.shares}
            rows.append(
                [
                    date_range(point.start, point.end, self.model.parameters.language),
                    str(point.mean.display)
                    if point.mean.display is not None
                    else labels["insufficient"],
                    point.coverage.display,
                    shares.get("red", "0%"),
                    shares.get("yellow", "0%"),
                    shares.get("green", "0%"),
                    shares.get(None, "0%"),
                ]
            )
        return self.table(
            rows,
            [*page_style.MONTH_FIXED_WIDTHS_PT, WIDTH - sum(page_style.MONTH_FIXED_WIDTHS_PT)],
        )

    def comparison(self) -> list[Flowable]:
        """Показать сохранённые истории, фактические основания и ссылки на методику."""
        labels, model = self.labels, self.model
        result: list[Flowable] = []
        if model.settings is not None:
            result.append(self.type.paragraph(labels["comparison"], heading=True))
            result.extend(self.legacy_comparison_settings())
        notes = comparison_notes(model)
        if notes:
            result.append(self.type.paragraph(labels["sources"], heading=True))
        for note, source in notes:
            result.append(
                Paragraph(
                    f'<link href="{escape(source, quote=True)}" '
                    f'color="{page_style.SOURCE_LINK_COLOR}">'
                    f"{self.type.markup(note)}</link>",
                    self.type.body,
                )
                if source
                else self.type.paragraph(note)
            )
        return result

    def legacy_comparison_settings(self) -> list[Flowable]:
        """Сохранить представление историй только для зафиксированного формата 1."""
        labels, model = self.labels, self.model
        settings = model.settings
        assert settings is not None
        result: list[Flowable] = []
        birth = (
            full_date(settings.birth_date, model.parameters.language)
            if settings.birth_date
            else labels["empty"]
        )
        result.append(
            self.type.paragraph(
                f"{labels['birth']}: {birth}; "
                f"{labels['sex']}: {labels.get(settings.sex or 'empty', labels['empty'])}"
            )
        )
        for key, history in (
            ("height", settings.height),
            ("personal", settings.personal),
            ("mode", settings.mode),
        ):
            rows = [
                [labels[key], labels["date"]],
                [
                    labels.get(str(history.base), str(history.base or labels["empty"])),
                    labels["base"],
                ],
            ]
            rows.extend(
                [
                    [
                        labels.get(str(change.value), str(change.value)),
                        full_date(change.date, model.parameters.language),
                    ]
                    for change in history.changes
                ]
            )
            result.append(self.table(rows, [WIDTH / 2, WIDTH / 2]))
        return result

    def story(self) -> Iterator[Flowable]:
        """Выдавать секции по порядку, сохраняя ленивую подачу таблиц и комментариев."""
        model, labels = self.model, self.labels
        yield from self._summary()
        if not model.parameters.include_comments:
            yield self.type.paragraph(labels["comments_excluded"])
        yield from self.charts()
        yield from self.comparison()
        yield self.type.paragraph(labels["memo"])
        yield self.type.paragraph(labels["raw"], heading=True)
        has_comments = yield from self._raw_tables()
        if has_comments:
            yield from self._comments()

    def _summary(self) -> Iterator[Flowable]:
        """Выдать заголовок, время снимка и сводку до графика."""
        model, labels = self.model, self.labels
        stats = model.calculated.statistics
        period = model.parameters.range
        am_display = stats.average_am.display if stats.average_am.display is not None else "-"
        pm_display = stats.average_pm.display if stats.average_pm.display is not None else "-"
        yield self.type.paragraph(labels["title"], heading=True)
        if model.parameters.name:
            yield Paragraph(self.type.markup(model.parameters.name), self.type.report_name)
        yield from (
            [
                self.type.paragraph(
                    date_range(period.start, period.end, model.parameters.language)
                    + f" | {period.timezone}"
                ),
                self.type.paragraph(
                    f"{labels['snapshot']}: "
                    + snapshot_time(model.prepared_at, period.timezone, model.parameters.language)
                ),
                self.type.paragraph(labels["summary"], heading=True),
                self.table(
                    [
                        [labels["average"], labels["maximum"], labels["coverage"]],
                        [
                            str(stats.average.display)
                            if stats.average.display is not None
                            else labels["insufficient"],
                            str(stats.maximum) if stats.maximum is not None else labels["none"],
                            f"{stats.coverage.display} "
                            f"({stats.coverage.count}/{stats.coverage.expected})",
                        ],
                    ],
                    [WIDTH / 3] * 3,
                ),
                self.type.paragraph(
                    f"{labels['complete']} - {stats.complete_days} · "
                    f"{labels['period_average']} · "
                    f"{labels['am']} - {am_display} · {labels['pm']} - {pm_display}"
                ),
            ]
        )
        yield self.table(
            [
                [labels["red"], labels["yellow"], labels["green"], labels["without"]],
                [
                    str(stats.counts.red),
                    str(stats.counts.yellow),
                    str(stats.counts.green),
                    str(stats.counts.without_comparison),
                ],
            ],
            [WIDTH / 4] * 4,
        )

    def _raw_tables(self) -> Generator[Flowable, None, bool]:
        """Выдать таблицы порциями и сообщить, нужен ли раздел комментариев."""
        labels = self.labels
        keys = ("date", "period", "pef", "percent", "symptoms")
        include_comments = self.model.parameters.include_comments
        headers = [labels[key] for key in keys]
        if include_comments:
            headers.append(labels["comment"])
        widths: list[float] = list(page_style.RAW_FIXED_WIDTHS_PT)
        # Симптомам достаётся остаток после фиксированных колонок и ссылок.
        comment_width = page_style.RAW_COMMENT_WIDTH_PT if include_comments else 0
        widths.append(WIDTH - sum(widths) - comment_width)
        if include_comments:
            widths.append(comment_width)
        rows: list[list[str | Flowable]] = [list(headers)]
        has_comments = False
        for entry, marker in self._numbered_entries():
            if marker is not None:
                has_comments = True
            rows.append(self._raw_row(entry, marker))
            # Ограничиваем размер отдельного LongTable; это не пропуск строк.
            if len(rows) - 1 == RAW_ROWS_PER_TABLE:
                yield self.table(rows, widths)
                rows = [list(headers)]
        if len(rows) > 1:
            yield self.table(rows, widths)
        return has_comments

    def _numbered_entries(self) -> Iterator[tuple[Entry, int | None]]:
        """Назначить сквозные номера непустым комментариям в порядке исходников."""
        marker = 0
        for entry in self.model.calculated.entries:
            if entry.measurement.comment:
                marker += 1
                yield entry, marker
            else:
                yield entry, None

    def _raw_row(self, entry: Entry, marker: int | None) -> list[str | Flowable]:
        """Сверстать измерение и при наличии номера связать его с комментарием."""
        model, labels = self.model, self.labels
        value = entry.measurement
        symptoms = (
            ", ".join(
                labels[key]
                for key in ("cough", "breathlessness", "wheezing", "chest_tightness")
                if getattr(value.symptoms, key)
            )
            or "-"
        )
        comparison = entry.comparison
        percent: str | Flowable = comparison.percent_display or "-"
        if model.format_version == ACTIVE_BASIS_FORMAT and comparison.zone:
            percent = Paragraph(
                self.type.markup(comparison.percent_display or "-")
                + "<br/>"
                + self.type.markup(labels[comparison.zone]),
                self.type.body,
            )
        row: list[str | Flowable] = [
            full_date(value.date, model.parameters.language),
            labels[value.period],
            str(value.pef),
            percent,
            symptoms,
        ]
        if model.parameters.include_comments:
            row.append(
                Paragraph(f'<link href="#comment-{marker}">[{marker}]</link>', self.type.body)
                if marker is not None
                else ""
            )
        return row

    def _comments(self) -> Iterator[Flowable]:
        """Нумеровать непустые комментарии в порядке таблицы, вёрстка по одному."""
        model, labels = self.model, self.labels
        yield self.type.paragraph(labels["comments"], heading=True)
        for entry, marker in self._numbered_entries():
            value = entry.measurement
            if marker is None:
                continue
            title = (
                f"[{marker}] "
                f"{full_date(value.date, model.parameters.language)} {labels[value.period]}"
            )
            # Только текущий комментарий становится Paragraph/LongTable.
            # Его текст и повтор заголовка при split сохраняются полностью.
            yield self.comment(title, value.comment, marker)
            yield Spacer(1, page_style.COMMENT_GAP_PT)


def render(model: ReportModel, destination: Path) -> None:
    """Записать полный PDF в выделенный файл; публикацией управляет сценарий job."""
    layout = ReportLayout(model)
    brand = BRAND_NAMES[model.parameters.language]
    document = SimpleDocTemplate(
        str(destination),
        pagesize=A4,
        leftMargin=page_style.PAGE_SIDE_MARGIN_PT,
        rightMargin=page_style.PAGE_SIDE_MARGIN_PT,
        topMargin=page_style.PAGE_TOP_MARGIN_PT,
        bottomMargin=page_style.PAGE_BOTTOM_MARGIN_PT,
        pageCompression=1,
        title=brand,
        author=brand,
        subject="",
        creator=brand,
    )
    document.build(
        [StoryFeed(layout.story())], onFirstPage=layout.footer, onLaterPages=layout.footer
    )
