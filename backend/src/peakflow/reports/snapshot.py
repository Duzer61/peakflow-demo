"""Короткий owner-scoped RR, вычисления после закрытия и отдельная фиксация модели."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from peakflow.calculations import models as c
from peakflow.calculations.calendar import local_today, resolve_detail
from peakflow.calculations.summaries import calculate
from peakflow.calculations.zones import active_zone_band
from peakflow.contract.diary import ReadContext
from peakflow.contract.reports import ReportParameters
from peakflow.db.queries import Queries
from peakflow.diary.comparison import resolve
from peakflow.diary.repository import DiaryRepository
from peakflow.errors import Rejected
from peakflow.reports.model import ReportModel, prepare


def build(engine: Engine, owner: UUID, parameters: ReportParameters, now: datetime) -> ReportModel:
    """Материализовать все данные/ревизии одним RR; renderer не получает Session."""
    with Session(engine) as session, session.begin():
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        q = Queries(session)
        account = q.one(
            "SELECT measurements_revision,comparison_revision FROM accounts "
            "WHERE id=:owner AND deleted_at IS NULL",
            owner=owner,
        )
        if account is None:
            raise Rejected("authentication_required")
        repo = DiaryRepository(session, owner)
        settings, _ = repo.settings()
        values = repo.measurements(parameters.range.start, parameters.range.end)
        measurement_revision = account["measurements_revision"]
        comparison_revision = account["comparison_revision"]
        # При выключении комментарии не выходят из RR в материализованный набор.
        measurements = tuple(
            c.Measurement(
                v.id,
                v.date,
                v.period,
                v.pef,
                c.Symptoms(**v.symptoms.model_dump()),
                v.comment if parameters.include_comments else "",
                v.revision,
            )
            for v in values
        )
    if not measurements:
        raise Rejected("report_empty")
    today = local_today(now, parameters.range.timezone)
    basis = resolve(settings, today)
    days = (parameters.range.end - parameters.range.start).days + 1
    # Старые принятые задания ещё могут иметь "days" для короткого периода.
    detail = resolve_detail(days, parameters.detail)
    parameters = parameters.model_copy(update={"detail": detail})
    context = ReadContext(
        range=parameters.range,
        measurements_revision=measurement_revision,
        comparison_revision=comparison_revision,
        calculation_version=basis.version,
        basis_id=basis.identity,
    )
    calculated = calculate(
        list(measurements),
        basis,
        parameters.range.start,
        parameters.range.end,
        today,
        parameters.detail,
    )
    return prepare(
        parameters,
        now,
        context,
        basis,
        calculated,
        (active_zone_band(parameters.range.start, parameters.range.end, basis),),
    )
