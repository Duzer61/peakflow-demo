"""Единое правило пустых строк для сохранения комментария и проекции PDF."""


def normalize_comment(value: str) -> str:
    """
    Оставить не более одной пустой строки между непустыми, убрать пустые края.

    CRLF/CR приводятся к LF. Пустой считается строка из пробелов и табуляций;
    пробелы/отступы непустой строки и обычные переносы сохраняются буквально.
    Лимит исходного ввода проверяет DTO до нормализации; функция не усекает текст.
    """
    lines: list[str] = []
    pending_blank = False
    for line in value.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line.strip(" \t"):
            if pending_blank:
                lines.append("")
            lines.append(line)
            pending_blank = False
        elif lines:
            # Отложенная пустая строка добавляется только перед следующим текстом:
            # хвостовые пустые строки не попадут в результат.
            pending_blank = True
    return "\n".join(lines)
