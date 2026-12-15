"""Локальные шрифты и безопасное представление обычного Unicode-текста."""

from html import escape
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph

FONT_DIR = Path(__file__).with_name("fonts")
# Имена должны совпадать при регистрации шрифтов и в стилях ReportLab.
BODY_FONT_NAME = "PFBody"
BOLD_FONT_NAME = "PFBold"
# Табуляция в печатном комментарии заменяется фиксированным числом пробелов.
TAB_SPACES = 4
BODY_TEXT_COLOR = "#37403f"
MUTED_TEXT_COLOR = "#6b7471"


class Typography:
    """Регистрировать встроенные TTF и владеть стилями одного документа."""

    def __init__(self) -> None:
        """Загрузить TTF из пакета; не обращаться к системным шрифтам или сети."""
        self.fonts = (
            TTFont(BODY_FONT_NAME, str(FONT_DIR / "DejaVuSans.ttf")),
            TTFont("PFSymbols", str(FONT_DIR / "NotoSansSymbols2-Regular.ttf")),
        )
        for font in self.fonts:
            pdfmetrics.registerFont(font)
        pdfmetrics.registerFont(TTFont(BOLD_FONT_NAME, str(FONT_DIR / "DejaVuSans-Bold.ttf")))
        self.body = ParagraphStyle(
            BODY_FONT_NAME,
            fontName=BODY_FONT_NAME,
            fontSize=9,
            leading=13,
            textColor=colors.HexColor(BODY_TEXT_COLOR),
            splitLongWords=True,
            spaceAfter=6,
            allowWidows=0,
            allowOrphans=0,
        )
        self.heading = ParagraphStyle(
            "PFHeading",
            parent=self.body,
            fontName=BOLD_FONT_NAME,
            fontSize=14,
            leading=20,
            spaceBefore=12,
            spaceAfter=9,
            keepWithNext=True,
        )
        self.report_name = ParagraphStyle(
            "PFReportName",
            parent=self.body,
            fontName=BOLD_FONT_NAME,
            fontSize=13,
            leading=18,
            spaceAfter=9,
            keepWithNext=True,
        )
        self.title = ParagraphStyle(
            "PFTitle",
            parent=self.heading,
            fontSize=22,
            leading=29,
        )

    def markup(self, text: str) -> str:
        """
        Экранировать разметку; сохранять переносы и явно обозначать редкие глифы.

        При отсутствии глифа в обоих TTF печатается обратимое [U+XXXX],
        а не невидимый .notdef. Это технический fallback, который ещё требует
        приёмки Unicode-набора; суррогаты/управляющие символы не исполняются.
        """
        parts: list[str] = []
        current = BODY_FONT_NAME
        line_start = True
        previous_space = False
        for char in text:
            if char == "\n":
                parts.append("<br/>")
                line_start, previous_space = True, False
                continue
            if char == " ":
                # Paragraph схлопывает обычный whitespace. Сохраняем отступы
                # и повторные пробелы, оставляя один обычный для переноса слов.
                parts.append("&#160;" if line_start or previous_space else " ")
                previous_space = True
                continue
            if char == "\r":
                parts.append("[U+000D]")
                continue
            if char == "\t":
                parts.append("&#160;" * TAB_SPACES)
                previous_space = True
                continue
            line_start, previous_space = False, False
            font = next((f for f in self.fonts if ord(char) in f.face.charToGlyph), None)
            name = font.fontName if font else BODY_FONT_NAME
            if name != current:
                if current != BODY_FONT_NAME:
                    parts.append("</font>")
                if name != BODY_FONT_NAME:
                    parts.append(f'<font name="{name}">')
                current = name
            parts.append(escape(char) if font else f"[U+{ord(char):04X}]")
        if current != BODY_FONT_NAME:
            parts.append("</font>")
        return "".join(parts)

    def paragraph(self, text: str, heading: bool = False) -> Paragraph:
        """Создать Paragraph только из экранированного пользовательского текста."""
        return Paragraph(self.markup(text), self.heading if heading else self.body)
