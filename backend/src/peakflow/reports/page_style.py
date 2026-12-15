"""Фиксированное оформление печатной страницы и таблиц. Размеры в пунктах."""

from reportlab.lib.pagesizes import A4

# Поля страницы задают общую ширину таблиц, графика и колонтитула.
PAGE_SIDE_MARGIN_PT = 48
PAGE_TOP_MARGIN_PT = 45
PAGE_BOTTOM_MARGIN_PT = 53
PAGE_CONTENT_WIDTH_PT = A4[0] - 2 * PAGE_SIDE_MARGIN_PT
# Frame SimpleDocTemplate добавляет свой внутренний отступ сверху и снизу.
FRAME_VERTICAL_PADDING_PT = 6
FRAME_CONTENT_HEIGHT_PT = (
    A4[1] - PAGE_TOP_MARGIN_PT - PAGE_BOTTOM_MARGIN_PT - 2 * FRAME_VERTICAL_PADDING_PT
)
# Нижний колонтитул лежит под основным содержимым.
FOOTER_BASELINE_PT = 31
FOOTER_FONT_SIZE_PT = 8

# Отступ применяется со всех сторон ячейки, в том числе при разрыве строки.
TABLE_CELL_PADDING_PT = 7
TABLE_HEADER_BACKGROUND = "#ecf2f0"
TABLE_RULE_COLOR = "#dfe5e1"
TABLE_RULE_WIDTH_PT = 0.3
# Месячная таблица отдаёт остаток ширины колонке «Без сравнения».
MONTH_DATE_WIDTH_PT = 93
MONTH_AVERAGE_WIDTH_PT = 84
MONTH_COVERAGE_WIDTH_PT = 88
MONTH_ZONE_WIDTH_PT = 54
MONTH_FIXED_WIDTHS_PT = (
    MONTH_DATE_WIDTH_PT,
    MONTH_AVERAGE_WIDTH_PT,
    MONTH_COVERAGE_WIDTH_PT,
    MONTH_ZONE_WIDTH_PT,
    MONTH_ZONE_WIDTH_PT,
    MONTH_ZONE_WIDTH_PT,
)
# После двух отступов название зоны помещается целиком в колонку сравнения.
RAW_DATE_WIDTH_PT = 79
RAW_PERIOD_WIDTH_PT = 55
RAW_PEF_WIDTH_PT = 57
RAW_COMPARISON_WIDTH_PT = 62
RAW_FIXED_WIDTHS_PT = (
    RAW_DATE_WIDTH_PT,
    RAW_PERIOD_WIDTH_PT,
    RAW_PEF_WIDTH_PT,
    RAW_COMPARISON_WIDTH_PT,
)
# В колонке ссылок помещается и заголовок. Остальная ширина отводится симптомам.
RAW_COMMENT_WIDTH_PT = 80
COMMENT_GAP_PT = 5
# Цвет ссылки на методику принадлежит оформлению текста отчёта.
SOURCE_LINK_COLOR = "#09675d"
