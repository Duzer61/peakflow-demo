"""Векторные графики по фиксированным серверным точкам, без новых расчётов ПСВ."""

from collections.abc import Sequence
from dataclasses import dataclass
from math import ceil, floor, log10

from reportlab.lib import colors
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import Flowable

from peakflow.calculations.models import PERIODS_PER_DAY, Detail, Period, Zone
from peakflow.calculations.results import Point, Sample
from peakflow.calculations.zones import ZoneBand
from peakflow.contract.common import Language
from peakflow.contract.reports import ReportAppearance
from peakflow.reports import chart_style as style
from peakflow.reports.presentation import compact_period_axis_label, month_label, period_axis_label
from peakflow.reports.typography import BODY_FONT_NAME, BODY_TEXT_COLOR, MUTED_TEXT_COLOR


def _scale_values(minimum: int, maximum: float) -> tuple[int, ...]:
    """Выбрать круглый шаг и вместить заданный диапазон в целое число делений."""
    span = max(style.SCALE_MIN_SPAN_PEF, maximum - minimum)
    ideal_step = span / style.SCALE_INTERVALS
    decade: int = 10 ** floor(log10(ideal_step))
    step = min(
        (decade * factor for factor in style.SCALE_STEP_FACTORS),
        key=lambda candidate: abs(candidate - ideal_step),
    )
    intervals = ceil(span / step)
    return tuple(minimum + index * step for index in range(intervals + 1))


@dataclass(frozen=True)
class _ChartGeometry:
    """Общие координаты области рисования и шаг календарных групп сегмента."""

    left: float
    bottom: float
    height: float
    width: float
    step: float


class Chart(Flowable):
    """Рисовать готовые точки одного сегмента, владея только параметрами оформления."""

    def __init__(
        self,
        points: Sequence[Point],
        detail: Detail,
        maximum: float,
        width: float,
        appearance: ReportAppearance = "lines",
        bands: tuple[ZoneBand, ...] = (),
        language: Language = "ru",
        *,
        minimum: int = 0,
        period_line_style: style.PeriodLineStyle = style.DEFAULT_PERIOD_LINE_STYLE,
    ) -> None:
        """
        Сохранить готовые точки и общий положительный масштаб без I/O.

        Точки идут в календарном порядке; periods содержит соседние AM/PM-пары,
        включая пустые слоты. Средние, доли и пороги уже рассчитаны сервером.
        """
        super().__init__()
        self.points, self.detail = points, detail
        self._scale_values = _scale_values(minimum if appearance == "lines" else 0, maximum)
        self.minimum, self.maximum = self._scale_values[0], self._scale_values[-1]
        self.zone_strip_space = (
            style.ZONE_STRIP_SPACE_PT if detail == "months" and appearance == "lines" else 0
        )
        self.width = width
        self._plot_height = (
            style.LINE_PLOT_HEIGHT_PT if appearance == "lines" else style.PLOT_HEIGHT_PT
        )
        self.height = (
            self._plot_height
            + style.PLOT_BOTTOM_PT
            + style.PLOT_TOP_PADDING_PT
            + self.zone_strip_space
        )
        self.appearance, self.bands = appearance, bands
        self.language = language
        self._alternating_periods = (
            detail == "periods" and appearance == "lines" and period_line_style == "alternating"
        )
        self._period_label_font_size = (
            self._fit_period_label_font() if self._alternating_periods else None
        )

    @property
    def compact_period_labels(self) -> bool:
        """Сообщить легенде, что у календарной группы одна общая подпись."""
        return self._alternating_periods and self._period_label_font_size is None

    def _fit_period_label_font(self) -> float | None:
        """Вместить полную подпись в слот с зазором либо перейти к общей дате."""
        width = max(
            (
                stringWidth(
                    period_axis_label(point.start, point.period, self.language),
                    BODY_FONT_NAME,
                    style.LABEL_FONT_SIZE_PT,
                )
                for point in self.points
                if point.period is not None
            ),
            default=0,
        )
        if not width:
            return style.LABEL_FONT_SIZE_PT
        slot = self._geometry().step / PERIODS_PER_DAY
        font_size = min(
            style.LABEL_FONT_SIZE_PT,
            style.LABEL_FONT_SIZE_PT * (slot - style.PERIOD_LABEL_GAP_PT) / width,
        )
        return font_size if font_size >= style.MIN_PERIOD_LABEL_FONT_SIZE_PT else None

    def patterned(self, x: float, y: float, width: float, height: float, zone: Zone | None) -> None:
        """Добавить штриховку к отсутствующему сравнению, отличая его от пропуска."""
        canvas = self.canv
        canvas.setFillColor(colors.HexColor(style.ZONE_COLORS[zone]))
        canvas.rect(x, y, width, height, stroke=0, fill=1)
        if zone is None:
            canvas.saveState()
            path = canvas.beginPath()
            path.rect(x, y, width, height)
            canvas.clipPath(path, stroke=0)
            canvas.setStrokeColor(colors.HexColor(style.MISSING_COMPARISON_HATCH_COLOR))
            spacing = style.HATCH_SPACING_PT
            for offset in range(-int(height), int(width) + spacing, spacing):
                canvas.line(x + offset, y, x + offset + height, y + height)
            canvas.restoreState()

    def draw(self) -> None:
        """
        Нарисовать сегмент в canvas, предоставленном ReportLab через drawOn.

        Чередующаяся линия прерывается в пустой день. Дневные и месячные
        линии прерываются при недоступной средней. Месячные доли сохраняются,
        а линии рисуются под маркерами.
        Сохранением/восстановлением внешнего состояния canvas управляет drawOn.
        """
        # Полоски занимают отдельную строку под подписями. Координаты
        # осей и чисел относительно верхнего края сегмента сохраняются.
        self.canv.translate(0, self.zone_strip_space)
        geometry = self._geometry()
        if self.appearance == "lines":
            self._draw_background(geometry)
        self._draw_scale(geometry)
        if self.appearance == "lines":
            self._draw_vertical_grid(geometry)
            self._draw_series(geometry)
            self.canv.setLineWidth(style.MARKER_STROKE_PT)
        self._draw_points(geometry)

    def _geometry(self) -> _ChartGeometry:
        """Оставить одинаковую ширину дня для одиночной точки и AM/PM-пары."""
        left = style.PLOT_LEFT_PT
        width = self.width - left - style.PLOT_RIGHT_PADDING_PT
        groups = (
            len(self.points) // PERIODS_PER_DAY if self.detail == "periods" else len(self.points)
        )
        return _ChartGeometry(
            left, style.PLOT_BOTTOM_PT, self._plot_height, width, width / max(1, groups)
        )

    def _draw_background(self, geometry: _ChartGeometry) -> None:
        """Преобразовать готовые пороги зон в светлый фон каждого слота."""
        canvas = self.canv
        unit = geometry.width / max(1, len(self.points))
        canvas.saveState()
        for index, point in enumerate(self.points):
            band = next((b for b in self.bands if b.start <= point.start <= b.end), None)
            if band and band.red_upper is not None and band.green_lower is not None:
                red = (
                    self._point_height(
                        max(self.minimum, min(self.maximum, band.red_upper)), geometry
                    )
                    - geometry.bottom
                )
                green = (
                    self._point_height(
                        max(self.minimum, min(self.maximum, band.green_lower)), geometry
                    )
                    - geometry.bottom
                )
                self._draw_background_slot(
                    geometry.left + index * unit, geometry.bottom, unit, geometry.height, red, green
                )
        canvas.restoreState()

    def _draw_background_slot(
        self, x: float, bottom: float, width: float, height: float, red: float, green: float
    ) -> None:
        """Залить три готовых интервала одного слота цветами фона."""
        canvas = self.canv
        intervals: tuple[tuple[float, float, Zone], ...] = (
            (0, red, "red"),
            (red, green, "yellow"),
            (green, height, "green"),
        )
        for low, high, zone in intervals:
            canvas.setFillColor(colors.HexColor(style.ZONE_BACKGROUND_COLORS[zone]))
            canvas.rect(x, bottom + low, width, max(0, high - low), stroke=0, fill=1)

    def _draw_scale(self, geometry: _ChartGeometry) -> None:
        """Нарисовать отметки общей шкалы, включая обе границы диапазона."""
        canvas = self.canv
        canvas.setFont(BODY_FONT_NAME, style.LABEL_FONT_SIZE_PT)
        canvas.setFillColor(colors.HexColor(MUTED_TEXT_COLOR))
        for value in self._scale_values:
            y = self._point_height(value, geometry)
            canvas.setStrokeColor(colors.HexColor(style.GRID_COLOR))
            canvas.setLineWidth(style.GRID_STROKE_PT)
            canvas.line(geometry.left, y, self.width, y)
            canvas.drawRightString(
                geometry.left - style.SCALE_LABEL_GAP_PT,
                y - style.SCALE_LABEL_DROP_PT,
                str(round(value)),
            )

    def _draw_vertical_grid(self, geometry: _ChartGeometry) -> None:
        """Провести лёгкие направляющие в центрах календарных слотов."""
        canvas = self.canv
        canvas.setStrokeColor(colors.HexColor(style.VERTICAL_GRID_COLOR))
        canvas.setLineWidth(style.GRID_STROKE_PT)
        for index, point in enumerate(self.points):
            if self._alternating_periods or point.period != "pm":
                centre, _ = self._point_position(index, point, geometry)
                canvas.line(centre, geometry.bottom, centre, geometry.bottom + geometry.height)

    def _draw_series(self, geometry: _ChartGeometry) -> None:
        """Соединить фактические точки через пустой слот неполного дня в общей линии."""
        canvas = self.canv
        canvas.setStrokeColor(colors.HexColor(style.SERIES_COLOR))
        canvas.setLineWidth(style.SERIES_STROKE_PT)
        previous: dict[Period | None, tuple[float, float] | None] = {}
        for index, point in enumerate(self.points):
            key = None if self._alternating_periods else point.period
            if point.mean.value is None:
                if self._alternating_periods:
                    # Соседний слот относится к тому же дню. Если он заполнен,
                    # линия проходит через пропуск, сохраняя координаты замеров.
                    partner = index + 1 if point.period == "am" else index - 1
                    if (
                        0 <= partner < len(self.points)
                        and self.points[partner].mean.value is not None
                    ):
                        continue
                previous[key] = None
                continue
            _, x = self._point_position(index, point, geometry)
            y = self._point_height(point.mean.value, geometry)
            last = previous.get(key)
            if last is not None:
                canvas.setDash(*style.PM_SERIES_DASH_PT) if key == "pm" else canvas.setDash()
                canvas.line(*last, x, y)
            previous[key] = (x, y)
        canvas.setDash()

    def _point_height(self, value: float, geometry: _ChartGeometry) -> float:
        """Перевести готовое значение ПСВ в координату на общей шкале."""
        return (
            geometry.bottom
            + (value - self.minimum) / (self.maximum - self.minimum) * geometry.height
        )

    def _draw_points(self, geometry: _ChartGeometry) -> None:
        """Подписать календарь и нанести маркеры, столбцы и месячные доли."""
        if self._period_label_font_size is not None:
            self.canv.setFont(BODY_FONT_NAME, self._period_label_font_size)
        coverage_y = (
            style.SPLIT_DATE_COVERAGE_BASELINE_PT
            if self._split_calendar_label
            else style.COVERAGE_BASELINE_PT
        )
        for index, point in enumerate(self.points):
            centre, x = self._point_position(index, point, geometry)
            self._draw_calendar_label(point, centre, geometry.step)
            self._draw_zone_strip(point, centre, geometry.step)
            if point.mean.value is None:
                if self.detail == "months":
                    self.canv.drawCentredString(x, coverage_y, point.coverage.display)
                continue
            y = self._point_height(point.mean.value, geometry)
            if self.appearance == "bars":
                self._draw_bar(point, x, y, geometry, coverage_y)
            else:
                self._draw_marker(point, x, y, coverage_y)

    def _point_position(
        self, index: int, point: Point, geometry: _ChartGeometry
    ) -> tuple[float, float]:
        """Вернуть центры подписи и слота AM/PM независимо от наличия второго замера."""
        if self._alternating_periods:
            slot = geometry.step / PERIODS_PER_DAY
            centre = geometry.left + (index + 0.5) * slot
            return centre, centre
        grouped = self.detail == "periods"
        centre = (
            geometry.left + ((index // PERIODS_PER_DAY if grouped else index) + 0.5) * geometry.step
        )
        if not grouped:
            return centre, centre
        offset = min(style.PERIOD_MAX_OFFSET_PT, geometry.step * style.PERIOD_OFFSET_GROUP_FRACTION)
        x = centre - offset if point.period == "am" else centre + offset
        return centre, x

    @property
    def _split_calendar_label(self) -> bool:
        """Использовать две строки для английской даты над полоской месячных долей."""
        return self.zone_strip_space > 0 and self.language == "en"

    def _draw_calendar_label(self, point: Point, centre: float, step: float) -> None:
        """Подписать слот либо группу; английский месяц и год разделить по строкам."""
        canvas = self.canv
        canvas.setFillColor(colors.HexColor(MUTED_TEXT_COLOR))
        baseline = style.CALENDAR_BASELINE_PT
        if self._alternating_periods and point.period is not None:
            if self.compact_period_labels:
                if point.period == "am":
                    group_centre = centre + step / (2 * PERIODS_PER_DAY)
                    canvas.drawCentredString(
                        group_centre,
                        baseline,
                        compact_period_axis_label(point.start, self.language),
                    )
                return
            canvas.drawCentredString(
                centre, baseline, period_axis_label(point.start, point.period, self.language)
            )
            return
        label = (
            month_label(point.start, self.language)
            if self.detail == "months"
            else point.start.strftime("%d")
        )
        if self._split_calendar_label:
            # При 12 месяцах год рядом с названием месяца сближает подписи.
            month, _, year = label.partition(" ")
            canvas.drawCentredString(centre, baseline + style.CALENDAR_SPLIT_OFFSET_PT, month)
            canvas.drawCentredString(centre, baseline - style.CALENDAR_SPLIT_OFFSET_PT, year)
        elif point.period != "pm":
            canvas.drawCentredString(centre, baseline, label)

    def _draw_zone_strip(self, point: Point, centre: float, step: float) -> None:
        """Вывести готовые месячные доли независимо от доступности средней."""
        if not self.zone_strip_space or not point.shares:
            return
        strip_width = min(style.ZONE_STRIP_MAX_WIDTH_PT, step * style.ZONE_STRIP_GROUP_FRACTION)
        bottom = -(style.ZONE_STRIP_HEIGHT_PT + style.ZONE_STRIP_TOP_GAP_PT)
        left_edge = centre - strip_width / 2
        for share in point.shares:
            width = strip_width * share.fraction
            if width:
                self.patterned(left_edge, bottom, width, style.ZONE_STRIP_HEIGHT_PT, share.zone)
            left_edge += width

    def _draw_bar(
        self, point: Point, x: float, y: float, geometry: _ChartGeometry, coverage_y: float
    ) -> None:
        """Выбрать месячный составной столбец либо заливку с общей рамкой AM/PM."""
        if self.detail == "months":
            self._draw_month_bar(point, x, y, geometry.bottom, coverage_y)
            return
        width = self._bar_width(point, geometry.step)
        self._draw_bar_fill(point, x, y, geometry.bottom, width)
        canvas = self.canv
        canvas.setStrokeColor(colors.HexColor(style.BAR_OUTLINE_COLOR))
        canvas.setLineWidth(style.BAR_OUTLINE_STROKE_PT)
        canvas.setDash(*style.PM_BAR_DASH_PT) if point.period == "pm" else canvas.setDash()
        canvas.rect(x - width / 2, geometry.bottom, width, y - geometry.bottom, stroke=1, fill=0)
        canvas.setDash()

    def _bar_width(self, point: Point, step: float) -> float:
        """Вычислить единую ширину заливки и рамки, сузив неполный дневной столбец."""
        if self.detail == "periods":
            return min(style.PERIOD_BAR_MAX_WIDTH_PT, step * style.PERIOD_BAR_GROUP_FRACTION)
        width = min(style.DAILY_BAR_MAX_WIDTH_PT, step * style.DAILY_BAR_GROUP_FRACTION)
        if self.detail == "days" and not (point.am and point.pm):
            parts, total = style.SINGLE_DAILY_BAR_WIDTH_PARTS
            return width * parts / total
        return width

    def _draw_bar_fill(self, point: Point, x: float, y: float, bottom: float, width: float) -> None:
        """Заполнить дневные половины либо одно исходное измерение его готовой зоной."""
        if self.detail == "days" and point.am and point.pm:
            half_height = (y - bottom) / 2
            self.patterned(x - width / 2, bottom, width, half_height, point.am.comparison.zone)
            self.patterned(
                x - width / 2, bottom + half_height, width, half_height, point.pm.comparison.zone
            )
            return
        sample = point.am or point.pm
        if sample:
            self.patterned(x - width / 2, bottom, width, y - bottom, sample.comparison.zone)

    def _draw_month_bar(
        self, point: Point, x: float, y: float, bottom: float, coverage_y: float
    ) -> None:
        """Разделить высоту месячного столбца по готовым долям и подписать среднюю."""
        current = bottom
        width = style.MONTH_BAR_WIDTH_PT
        for share in point.shares:
            height = (y - bottom) * share.fraction
            if height:
                self.patterned(x - width / 2, current, width, height, share.zone)
            current += height
        self.canv.setFillColor(colors.HexColor(BODY_TEXT_COLOR))
        self._draw_month_values(point, x, y, coverage_y)

    def _draw_marker(self, point: Point, x: float, y: float, coverage_y: float) -> None:
        """Показать месячную среднюю, дневной круг либо исходный замер."""
        canvas = self.canv
        if self.detail == "months":
            canvas.setFillColor(colors.HexColor(style.MONTH_MARKER_COLOR))
            canvas.circle(x, y, style.MONTH_MARKER_RADIUS_PT, stroke=1, fill=1)
            self._draw_month_values(point, x, y, coverage_y)
        elif self.detail == "days":
            self._draw_daily_marker(point, x, y)
        else:
            sample = point.am or point.pm
            if sample:
                canvas.setFillColor(colors.HexColor(style.ZONE_COLORS[sample.comparison.zone]))
                radius = style.PERIOD_MARKER_RADIUS_PT
                if point.period == "pm" and not self._alternating_periods:
                    diameter = radius * 2
                    canvas.rect(x - radius, y - radius, diameter, diameter, stroke=1, fill=1)
                else:
                    canvas.circle(x, y, radius, stroke=1, fill=1)

    def _draw_daily_marker(self, point: Point, x: float, y: float) -> None:
        """Ограничить заливку дневной точки кругом с одним внешним контуром."""
        canvas = self.canv
        radius = style.DAILY_MARKER_RADIUS_PT
        zone = point.am.comparison.zone if point.am else None
        uniform = point.am is not None and point.pm is not None and zone == point.pm.comparison.zone
        if uniform and zone is not None:
            canvas.setFillColor(colors.HexColor(style.ZONE_COLORS[zone]))
            canvas.circle(x, y, radius, stroke=1, fill=1)
            return

        canvas.saveState()
        path = canvas.beginPath()
        path.circle(x, y, radius)
        canvas.clipPath(path, stroke=0)
        if uniform:
            self.patterned(x - radius, y - radius, 2 * radius, 2 * radius, zone)
        else:
            self._draw_daily_half(point.am, x - radius, y, radius)
            self._draw_daily_half(point.pm, x, y, radius)
        canvas.restoreState()
        canvas.circle(x, y, radius, stroke=1, fill=0)

    def _draw_daily_half(self, sample: Sample | None, left: float, y: float, radius: float) -> None:
        """Заполнить полукруг зоной или оставить белую половину с чертой при пропуске."""
        if sample is not None:
            self.patterned(left, y - radius, radius, 2 * radius, sample.comparison.zone)
            return
        canvas = self.canv
        canvas.setFillColor(colors.white)
        canvas.rect(left, y - radius, radius, 2 * radius, stroke=0, fill=1)
        quarter = radius / 4
        canvas.line(left + quarter, y, left + radius - quarter, y)

    def _draw_month_values(self, point: Point, x: float, y: float, coverage_y: float) -> None:
        """Подписать готовые среднюю и полноту в выбранном цвете текущего элемента."""
        self.canv.drawCentredString(x, y + style.MEAN_LABEL_GAP_PT, str(point.mean.display))
        self.canv.drawCentredString(x, coverage_y, point.coverage.display)
