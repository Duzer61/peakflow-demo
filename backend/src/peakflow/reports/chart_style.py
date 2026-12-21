"""Фиксированные размеры и палитра PDF-графика. Размеры заданы в пунктах."""

from collections.abc import Mapping
from typing import Literal

from peakflow.calculations.calendar import SEPARATE_PERIODS_MAX_DAYS
from peakflow.calculations.models import Zone

type PeriodLineStyle = Literal["alternating", "separate"]
# Выберите "separate", чтобы вернуть две линии и прежние обозначения в PDF.
DEFAULT_PERIOD_LINE_STYLE: PeriodLineStyle = "alternating"

# Область построения внутри одного сегмента.
CHART_HEIGHT_PT = 230
PLOT_LEFT_PT = 38.0
PLOT_BOTTOM_PT = 35.0
PLOT_RIGHT_PADDING_PT = 5
PLOT_TOP_PADDING_PT = 20
PLOT_HEIGHT_PT = CHART_HEIGHT_PT - PLOT_BOTTOM_PT - PLOT_TOP_PADDING_PT
LINE_PLOT_HEIGHT_PT = 216

# Шкала и подписи. Две строки английской даты расходятся от общей базовой линии.
SCALE_INTERVALS = 5
SCALE_MIN_SPAN_PEF = 100
LINE_SCALE_TRIMMED_BOTTOM_PEF = 100
SCALE_STEP_FACTORS = (1, 2, 5, 10)
SCALE_LABEL_GAP_PT = 6
SCALE_LABEL_DROP_PT = 3
LABEL_FONT_SIZE_PT = 8
MIN_PERIOD_LABEL_FONT_SIZE_PT = 7
PERIOD_LABEL_GAP_PT = 1.5
CALENDAR_BASELINE_PT = 17
CALENDAR_SPLIT_OFFSET_PT = 5
COVERAGE_BASELINE_PT = 6
SPLIT_DATE_COVERAGE_BASELINE_PT = 2
MEAN_LABEL_GAP_PT = 6

# Полоска месячных долей занимает собственную строку под подписями.
ZONE_STRIP_HEIGHT_PT = 7
ZONE_STRIP_TOP_GAP_PT = 1
ZONE_STRIP_BOTTOM_PADDING_PT = 2
ZONE_STRIP_SPACE_PT = ZONE_STRIP_HEIGHT_PT + ZONE_STRIP_TOP_GAP_PT + ZONE_STRIP_BOTTOM_PADDING_PT
ZONE_STRIP_MAX_WIDTH_PT = 30
ZONE_STRIP_GROUP_FRACTION = 0.78

# Размеры столбцов, смещения и маркеры.
PERIOD_MAX_OFFSET_PT = 6.5
PERIOD_OFFSET_GROUP_FRACTION = 0.18
PERIOD_BAR_MAX_WIDTH_PT = 11
PERIOD_BAR_GROUP_FRACTION = 0.28
DAILY_BAR_MAX_WIDTH_PT = 24
DAILY_BAR_GROUP_FRACTION = 0.7
SINGLE_DAILY_BAR_WIDTH_PARTS = (2, 3)
MONTH_BAR_WIDTH_PT = 18
# Радиусы линий соответствуют 8 и 9 px при 96 dpi.
PERIOD_MARKER_RADIUS_PT = 3
DAILY_MARKER_RADIUS_PT = PERIOD_MARKER_RADIUS_PT + 0.375
MONTH_MARKER_RADIUS_PT = DAILY_MARKER_RADIUS_PT
MONTH_MARKER_COLOR = "#8ca69d"

# Линии и заливки. Штриховка и текст имеют разные роли при совпадающих цветах.
ZONE_COLORS: Mapping[Zone | None, str] = {
    "red": "#b94343",
    "yellow": "#e5b84a",
    "green": "#257747",
    None: "#bbc1c9",
}
ZONE_BACKGROUND_COLORS: Mapping[Zone, str] = {
    "red": "#fbe1eb",
    "yellow": "#fff4d7",
    "green": "#d9f7eb",
}
MISSING_COMPARISON_HATCH_COLOR = "#6b7471"
HATCH_SPACING_PT = 6
GRID_COLOR = "#dfe5e1"
VERTICAL_GRID_COLOR = "#d7e1e0"
GRID_STROKE_PT = 0.4
SERIES_COLOR = "#086889"
SERIES_STROKE_PT = 1.5
MARKER_STROKE_PT = 1.125
BAR_OUTLINE_COLOR = "#507983"
BAR_OUTLINE_STROKE_PT = 0.8
PM_SERIES_DASH_PT = (4, 3)
PM_BAR_DASH_PT = (3, 2)


# Запас над максимальной точкой или порогом оставляет место для подписей.
SCALE_HEADROOM_FACTOR = 1.1
EMPTY_SCALE_MAX_PEF = 100
# Вместимость одной печатной страницы без наложения подписей дат.
MONTH_GROUPS_PER_SEGMENT = 12
DAY_GROUPS_PER_SEGMENT = 31
# На одном графике помещается весь диапазон исходных замеров из дневника.
PERIOD_LINE_GROUPS_PER_SEGMENT = SEPARATE_PERIODS_MAX_DAYS
