"""Изолированная ресурсная проба PDF на синтетике, без БД и личного содержимого."""

import argparse
import json
import resource
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import UUID

from peakflow.calculations.calendar import range_end_limit
from peakflow.calculations.comparison import active_basis
from peakflow.calculations.models import (
    PERIODS,
    PERIODS_PER_DAY,
    Change,
    History,
    Measurement,
    Mode,
    Settings,
    Symptoms,
)
from peakflow.calculations.summaries import calculate
from peakflow.calculations.zones import active_zone_band, zone_bands
from peakflow.contract.common import DateRange
from peakflow.measurements.limits import COMMENT_MAX
from peakflow.reports.limits import REPORT_COMMENT_CODEPOINTS_MAX
from peakflow.reports.model import (
    CommentsLimitExceeded,
    FixedContext,
    FixedRange,
    ReportParameters,
    prepare,
)
from peakflow.reports.renderer import render


def probe_comment(
    index: int, count: int, budget: int, spread: bool, multiline: bool, empty_lines: bool
) -> str:
    """Распределить точный бюджет без изменения числа исходных измерений."""
    if spread:
        base, remainder = divmod(budget, count)
        length = base + (index < remainder)
    else:
        length = min(COMMENT_MAX, max(0, budget - index * COMMENT_MAX))
    if not length:
        return ""
    if empty_lines:
        return "\n" * (length - 1) + "Z"
    pattern = "Я\n" if multiline else "Комментарий abc <>& ж é 🌿 "
    # Последний знак гарантирует точную длину, даже если шаблон заканчивается переносом.
    repeats = (length - 1 + len(pattern) - 1) // len(pattern)
    return (pattern * repeats)[: length - 1] + "Z"


def main() -> None:
    """Измерить модель и полный render; выводить только безопасные агрегаты ресурсов."""
    # Начало в високосный год включает максимальное число дней в текущем пятилетии.
    first = date(2016, 1, 1)
    max_days = (range_end_limit(first) - first).days + 1
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--days", type=int, default=max_days)
    parser.add_argument("--multiline", action="store_true")
    parser.add_argument("--empty-lines", action="store_true")
    parser.add_argument("--language", choices=("ru", "en"), default="ru")
    parser.add_argument("--comment-budget", type=int)
    parser.add_argument("--spread", action="store_true")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dense-settings", action="store_true")
    modes.add_argument("--current-detail", choices=("days", "months"))
    parser.add_argument("--without-comments", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.days <= max_days:
        raise ValueError("probe_days_invalid")
    started = time.monotonic()
    last = first + timedelta(days=args.days - 1)
    period = DateRange(start=first, end=last, timezone="Europe/Moscow")
    settings = Settings(personal=History(600), mode=History[Mode]("personal"))
    if args.dense_settings:
        # Отдельная предельная проба: три независимые истории меняются ежедневно
        # на всём пятилетии; таблицы параметров тоже входят в полный отчёт.
        settings = Settings(
            birth_date=date(1970, 1, 1),
            sex="male",
            height=History(
                170,
                tuple(Change(first + timedelta(days=i), 170 + i % 10) for i in range(1, args.days)),
            ),
            personal=History(
                600,
                tuple(Change(first + timedelta(days=i), 580 + i % 40) for i in range(1, args.days)),
            ),
            mode=History[Mode](
                "personal",
                tuple(
                    Change[Mode](first + timedelta(days=i), "predicted" if i % 2 else "personal")
                    for i in range(1, args.days)
                ),
            ),
        )
    maximum = args.days * PERIODS_PER_DAY * COMMENT_MAX
    default_budget = (
        maximum if args.without_comments else min(REPORT_COMMENT_CODEPOINTS_MAX, maximum)
    )
    budget = args.comment_budget if args.comment_budget is not None else default_budget
    if not 0 <= budget <= maximum:
        raise ValueError("probe_comment_budget_invalid")
    values = [
        Measurement(
            UUID(int=index * PERIODS_PER_DAY + slot_index + 1),
            first + timedelta(days=index),
            slot,
            200 + (index * 13) % 600,
            Symptoms(True, True, True, True),
            probe_comment(
                index * PERIODS_PER_DAY + slot_index,
                args.days * PERIODS_PER_DAY,
                budget,
                args.spread,
                args.multiline,
                args.empty_lines,
            ),
        )
        for index in range(args.days)
        for slot_index, slot in enumerate(PERIODS)
    ]
    basis = active_basis(last, "personal", None, None, None, 600) if args.current_detail else None
    calculated = calculate(
        values, basis or settings, first, last, last, args.current_detail or "days"
    )
    bands = (
        (active_zone_band(first, last, basis),)
        if basis
        else zone_bands(first, last, last, settings)
    )
    context = FixedContext(
        range=FixedRange.model_validate(period.model_dump()),
        measurements_revision=len(values),
        comparison_revision=1,
        calculation_version=calculated.calculation_version,
        basis_id=basis.identity if basis else None,
    )
    try:
        model = prepare(
            ReportParameters(
                range=period,
                language=args.language,
                name="Синтетическая проба",
                detail=calculated.detail,
                include_comments=not args.without_comments,
            ),
            datetime(2026, 11, 2, tzinfo=UTC),
            context,
            basis or settings,
            calculated,
            bands,
        )
    except CommentsLimitExceeded as error:
        print(
            json.dumps(
                {
                    "phase": "rejected",
                    "code": "report_comments_limit",
                    "total": error.total,
                    "limit": error.limit,
                }
            ),
            flush=True,
        )
        raise SystemExit(2) from None

    model_bytes = len(model.model_dump_json().encode())
    prepared = time.monotonic()
    print(
        json.dumps(
            {
                "phase": "model",
                "days": args.days,
                "records": len(values),
                "source_comment_codepoints": sum(len(v.comment) for v in values),
                "comment_codepoints": sum(
                    len(e.measurement.comment) for e in model.calculated.entries
                ),
                "include_comments": model.parameters.include_comments,
                "model_bytes": model_bytes,
                "seconds": prepared - started,
            }
        ),
        flush=True,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    render(model, args.output)
    usage = resource.getrusage(resource.RUSAGE_SELF)
    print(
        json.dumps(
            {
                "phase": "complete",
                "render_seconds": time.monotonic() - prepared,
                "total_seconds": time.monotonic() - started,
                "cpu_seconds": usage.ru_utime + usage.ru_stime,
                "peak_rss_kib": usage.ru_maxrss,
                "pdf_bytes": args.output.stat().st_size,
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
