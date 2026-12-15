"""Согласованные чтения и адаптация чистого расчётного ядра."""

from dataclasses import asdict
from datetime import date, datetime
from fractions import Fraction
from typing import Any

from peakflow.auth.access import Access
from peakflow.calculations import models as c
from peakflow.calculations.calendar import local_today, resolve_detail
from peakflow.calculations.comparison import ActiveBasis, compare_active
from peakflow.calculations.formatting import half_up
from peakflow.calculations.results import Point, Statistics
from peakflow.calculations.summaries import calculate
from peakflow.calculations.zones import active_zone_band
from peakflow.contract import models as m
from peakflow.diary.comparison import resolve
from peakflow.diary.snapshot import (
    HISTORY_CURSOR_PURPOSE,
    HISTORY_CURSOR_VERSION,
    Snapshot,
    history_cursor,
)
from peakflow.errors import Rejected
from peakflow.measurements.limits import HISTORY_DAYS
from peakflow.security.signing import sign


def entry(value: m.Measurement, basis: ActiveBasis) -> dict[str, Any]:
    """Вычислить сравнение исходника; asdict применяется только к чистому результату."""
    return {
        "measurement": value.model_dump(mode="json"),
        "comparison": asdict(compare_active(value.pef, basis)),
        "basis_id": basis.identity,
    }


def context(account: Access, period: m.DateRange, basis: ActiveBasis) -> m.ReadContext:
    """Связать обе ревизии и версию вычислений с фактическим диапазоном."""
    return m.ReadContext(
        range=period,
        measurements_revision=account.measurements_revision,
        comparison_revision=account.comparison_revision,
        calculation_version=basis.version,
        basis_id=basis.identity,
    )


def page(
    repo: Snapshot, basis: ActiveBasis, ctx: m.ReadContext, before: date | None = None
) -> dict[str, Any]:
    """Выбрать полные дни и связать следующий cursor с owner и всем контекстом."""
    dates = repo.dates(ctx.range.start, ctx.range.end, before)
    page_dates = dates[:HISTORY_DAYS]
    days = []
    if page_dates:
        values = repo.measurements(page_dates[-1], page_dates[0])
        for day in page_dates:
            slots = {v.period: entry(v, basis) for v in values if v.date == day}
            days.append({"date": day.isoformat(), "am": slots.get("am"), "pm": slots.get("pm")})
    cursor = (
        sign(
            {
                "purpose": HISTORY_CURSOR_PURPOSE,
                "v": HISTORY_CURSOR_VERSION,
                "owner": str(repo.owner),
                "context": ctx.model_dump(mode="json"),
                "before": page_dates[-1].isoformat(),
            }
        )
        if len(dates) > HISTORY_DAYS
        else None
    )
    return {"context": ctx.model_dump(mode="json"), "days": days, "next_cursor": cursor}


def read(
    action: str,
    data: dict[str, Any],
    target: str | None,
    account: Access,
    repo: Snapshot,
    now: datetime,
) -> dict[str, Any]:
    """Собрать публичные DTO из закрытого снимка без SQL и живой транзакции."""
    if action == "history":
        ctx, before = history_cursor(data["cursor"], repo.owner)
        today = local_today(now, ctx.range.timezone)
        basis = resolve(repo.settings(), today)
        if ctx != context(account, ctx.range, basis):
            raise Rejected("read_context_changed")
        return page(repo, basis, ctx, before)
    timezone = data.get("timezone", "UTC")
    today = local_today(now, timezone)
    basis = resolve(repo.settings(), today)
    if action == "comparison":
        return {
            "revision": account.comparison_revision,
            "settings": repo.settings().model_dump(mode="json"),
            "comparison": asdict(basis.value),
            "last_personal_pef": repo.last_personal_pef,
        }
    if action == "measurement":
        value = repo.measurement(target or "")
        if value is None:
            raise Rejected("resource_not_found")
        return entry(value, basis)
    if action == "today":
        slots = {v.period: entry(v, basis) for v in repo.measurements(today, today)}
        return {
            "local": {
                "server_time": now.isoformat(),
                "today": today.isoformat(),
                "timezone": timezone,
            },
            "basis_id": basis.identity,
            "am": slots.get("am"),
            "pm": slots.get("pm"),
        }
    return _overview(m.OverviewRequest.model_validate(data), account, repo, basis, today, now)


def _overview(
    request: m.OverviewRequest,
    account: Access,
    repo: Snapshot,
    basis: ActiveBasis,
    today: date,
    now: datetime,
) -> dict[str, Any]:
    """Собрать обзор из одного закрытого снимка и одной действующей основы ПСВ."""
    if request.end > today:
        raise Rejected("range_invalid")
    period = m.DateRange(start=request.start, end=request.end, timezone=request.timezone)
    try:
        detail = resolve_detail((period.end - period.start).days + 1, request.detail)
    except ValueError:
        raise Rejected("range_invalid") from None
    ctx = context(account, period, basis)
    values = repo.measurements(request.start, request.end)
    # Полный результат включает исходники; никогда не отправляется в журнал/exception locals.
    calculated = calculate(
        [
            c.Measurement(
                v.id,
                v.date,
                v.period,
                v.pef,
                c.Symptoms(**v.symptoms.model_dump()),
                v.comment,
                v.revision,
            )
            for v in values
        ],
        basis,
        request.start,
        request.end,
        today,
        detail,
    )
    band = active_zone_band(request.start, request.end, basis)
    return {
        "local": {
            "server_time": now.isoformat(),
            "today": today.isoformat(),
            "timezone": request.timezone,
        },
        "context": ctx.model_dump(mode="json"),
        "detail": calculated.detail,
        "has_earlier_measurements": repo.has_earlier_measurements,
        "points": _point_payloads(calculated.points),
        "comparison": asdict(basis.value),
        "zone_bands": [
            asdict(band) | {"start": band.start.isoformat(), "end": band.end.isoformat()}
        ],
        "statistics": _statistics_payload(calculated.statistics),
        "history": page(repo, basis, ctx),
    }


def _point_payloads(points: tuple[Point, ...]) -> list[dict[str, Any]]:
    """Передать исходные AM/PM и готовые численные проекции в контракт графика."""
    return [
        {
            "start": p.start.isoformat(),
            "end": p.end.isoformat(),
            "period": p.period,
            "pef": p.mean.value,
            "count": p.coverage.count,
            "comparison": asdict(
                sample.comparison if p.period and (sample := p.am or p.pm) else c.Comparison(None)
            ),
            "red_count": p.counts.red,
            "yellow_count": p.counts.yellow,
            "green_count": p.counts.green,
            "without_comparison_count": p.counts.without_comparison,
            "mean": asdict(p.mean),
            "coverage": asdict(p.coverage),
            "am": asdict(p.am) if p.am else None,
            "pm": asdict(p.pm) if p.pm else None,
            "shares": [asdict(share) for share in p.shares],
        }
        for p in points
    ]


def _statistics_payload(stats: Statistics) -> dict[str, Any]:
    """Сохранить точное округление покрытия и прежние поля сводки API."""
    return {
        "measurement_count": stats.coverage.count,
        "expected_slots": stats.coverage.expected,
        "complete_days": stats.complete_days,
        "average_pef": stats.average.value,
        "maximum_pef": stats.maximum,
        "coverage_percent": half_up(Fraction(stats.coverage.count * 100, stats.coverage.expected)),
        "average_am": stats.average_am.value,
        "average_pm": stats.average_pm.value,
        "red_count": stats.counts.red,
        "yellow_count": stats.counts.yellow,
        "green_count": stats.counts.green,
        "without_comparison_count": stats.counts.without_comparison,
        "coverage": asdict(stats.coverage),
        "average": asdict(stats.average),
        "am_mean": asdict(stats.average_am),
        "pm_mean": asdict(stats.average_pm),
    }
