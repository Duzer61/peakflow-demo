"""Текстовая и HTML-вёрстка встроенных писем и сообщений администратора."""

from email.message import EmailMessage
from html import escape

from peakflow.branding import BRAND_EN, BRAND_RU
from peakflow.mail.templates import (
    CODE_ADVICE_EN,
    CODE_ADVICE_RU,
    CODE_LABEL_EN,
    CODE_LABEL_RU,
    DEFAULT_SUBJECT,
    GENERIC_CODE,
    GENERIC_SECURITY,
    TEMPLATES,
    Copy,
)

PANEL_MAX_WIDTH_PX = 560
CANVAS_STYLE = (
    "font-family:Arial,sans-serif;color:#18332f;background-color:#f1f6f4;"
    "font-size:16px;line-height:1.5"
)
PANEL_STYLE = (
    "background-color:#ffffff;border:1px solid #d6e4df;border-top:4px solid #176554;"
    "overflow-wrap:anywhere;word-break:break-word"
)
BRAND_STYLE = "margin:0 0 14px;color:#176554;font-size:16px;font-weight:700"
TITLE_STYLE = "margin:0 0 4px;font-size:24px;line-height:1.25"
SUBTITLE_STYLE = "margin:0;color:#3e5d56;font-size:17px;line-height:1.4"
CODE_STYLE = (
    "margin:18px 0 0;padding:10px 14px;border:1px solid #b7d7cb;border-radius:8px;"
    "background-color:#edf7f2;color:#104f42;font-family:Consolas,monospace;"
    "font-size:32px;font-weight:700;letter-spacing:.12em;line-height:1.25"
)
COPY_STYLE = "margin:18px 0 0;font-size:16px;line-height:1.5"
LANGUAGE_DIVIDER_STYLE = "margin:20px 0 0;border:0;border-top:1px solid #d6e4df"


def text_section(title: str, detail: str, advice: str, code_line: str = "") -> str:
    """Оставить код отдельной строкой и сохранить тот же порядок абзацев."""
    return "\n\n".join(part for part in (title, code_line, detail, advice) if part)


def html_section(language: str, detail: str, advice: str) -> str:
    """Отметить язык абзацев для чтения вспомогательными технологиями."""
    paragraphs = "".join(
        f'<p style="{COPY_STYLE}">{escape(part)}</p>' for part in (detail, advice) if part
    )
    return f'<div lang="{language}">{paragraphs}</div>'


def html_panel(subject: str, heading: str, content: str, *, language: str = "") -> str:
    """Вставить безопасную разметку тела в общую колонку письма сервиса."""
    # Табличная колонка остаётся текучей в почтовых клиентах без медиазапросов.
    language_attr = f' lang="{escape(language)}"' if language else ""
    return f"""<!doctype html>
<html{language_attr}><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(subject)}</title></head>
<body style="margin:0;{CANVAS_STYLE}">
<table role="presentation" width="100%" style="{CANVAS_STYLE}">
<tr><td align="center" style="padding:16px 10px">
<table role="presentation" width="100%"
    style="max-width:{PANEL_MAX_WIDTH_PX}px;{PANEL_STYLE}">
<tr><td style="padding:22px 18px">
<p style="{BRAND_STYLE}"><span lang="ru">{BRAND_RU}</span> / <span lang="en">{BRAND_EN}</span></p>
<h1 style="{TITLE_STYLE}">{escape(heading)}</h1>
{content}
</td></tr></table>
</td></tr></table>
</body></html>"""


def html_body(copy: Copy, code: str | None, advice_ru: str, advice_en: str) -> str:
    """Собрать двуязычное встроенное письмо с одним выделенным блоком кода."""
    code_block = f'<p style="{CODE_STYLE}">{escape(code)}</p>' if code else ""
    content = (
        f'<p lang="en" style="{SUBTITLE_STYLE}">{escape(copy.title_en)}</p>'
        + code_block
        + html_section("ru", copy.detail_ru, advice_ru)
        + f'<hr style="{LANGUAGE_DIVIDER_STYLE}">'
        + html_section("en", copy.detail_en, advice_en)
    )
    return html_panel(copy.subject, copy.title_ru, content, language="ru")


def operator_html(subject: str, body: str) -> str:
    """Превратить пустые строки в границы абзацев, а переносы строк в HTML-переносы."""
    normalized = body.replace("\r\n", "\n").replace("\r", "\n")
    # Черновик передаётся как текст, поэтому разметку добавляем только после экранирования.
    paragraphs = "".join(
        f'<p style="{COPY_STYLE}">{escape(paragraph).replace("\n", "<br>")}</p>'
        for paragraph in normalized.split("\n\n")
        if paragraph.strip()
    )
    return html_panel(subject, subject, paragraphs)


def set_message_content(message: EmailMessage, payload: dict[str, str | None]) -> None:
    """Заполнить тему и MIME-части, поддерживая старые payload и черновики админки."""
    code = payload.get("code")
    template = TEMPLATES.get(payload.get("template") or "")
    if template is None and not code and (body := payload.get("body")):
        subject = payload.get("subject") or DEFAULT_SUBJECT
        message["Subject"] = subject
        message.set_content(body, cte="quoted-printable")
        if payload.get("kind") == "admin_message":
            message.add_alternative(
                operator_html(subject, body), subtype="html", cte="quoted-printable"
            )
        return

    copy = template or (GENERIC_CODE if code else GENERIC_SECURITY)
    advice_ru = CODE_ADVICE_RU if code else copy.advice_ru
    advice_en = CODE_ADVICE_EN if code else copy.advice_en
    russian = text_section(
        copy.title_ru, copy.detail_ru, advice_ru, f"{CODE_LABEL_RU}: {code}" if code else ""
    )
    english = text_section(
        copy.title_en, copy.detail_en, advice_en, f"{CODE_LABEL_EN}: {code}" if code else ""
    )
    message["Subject"] = (payload.get("subject") if template is None else None) or copy.subject
    message.set_content(f"{russian}\n\n{english}", cte="quoted-printable")
    message.add_alternative(
        html_body(copy, code, advice_ru, advice_en), subtype="html", cte="quoted-printable"
    )
