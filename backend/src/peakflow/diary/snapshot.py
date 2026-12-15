"""Материализованный снимок без Session для вычислений после закрытия транзакции."""

from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from peakflow.calculations.calendar import local_today
from peakflow.contract import models as m
from peakflow.diary.repository import DiaryRepository
from peakflow.errors import Rejected
from peakflow.measurements.limits import HISTORY_LOOKAHEAD_DAYS
from peakflow.security.signing import unsign

# Идентификаторы подписанного cursor сохраняются для уже выданных страниц.
HISTORY_CURSOR_PURPOSE = "diary-history"
HISTORY_CURSOR_VERSION = 1


@dataclass(frozen=True, repr=False)
class Snapshot:
    """Владеть ограниченными исходниками чтения; не хранить cookie/Session/engine."""

    owner: UUID
    parameters: m.ComparisonSettings
    values: list[m.Measurement]
    last_personal_pef: int | None
    has_earlier_measurements: bool = False

    def settings(self) -> m.ComparisonSettings:
        """Вернуть параметры того же снимка, что и измерения."""
        return self.parameters

    def measurement(self, identity: str) -> m.Measurement | None:
        """Найти ранее owner-scoped исходник без нового запроса БД."""
        return next((v for v in self.values if str(v.id) == identity), None)

    def measurements(self, start: date, end: date) -> list[m.Measurement]:
        """Выбрать поддиапазон неизменного набора для адаптации ответа."""
        return [v for v in self.values if start <= v.date <= end]

    def dates(self, start: date, end: date, before: date | None) -> list[date]:
        """Получить полные дни и дату для проверки продолжения, сохранив AM/PM."""
        return sorted(
            {
                v.date
                for v in self.values
                if start <= v.date <= end and (before is None or v.date < before)
            },
            reverse=True,
        )[:HISTORY_LOOKAHEAD_DAYS]


def history_cursor(value: str, owner: UUID) -> tuple[m.ReadContext, date]:
    """Проверить MAC/назначение/владельца до чтения его диапазона из БД."""
    try:
        cursor = unsign(value)
        if (
            cursor["v"] != HISTORY_CURSOR_VERSION
            or cursor["purpose"] != HISTORY_CURSOR_PURPOSE
            or cursor["owner"] != str(owner)
        ):
            raise ValueError
        if "basis_id" not in cursor["context"]:
            raise Rejected("read_context_changed")
        ctx = m.ReadContext.model_validate(cursor["context"])
        before = date.fromisoformat(cursor["before"])
        if not ctx.range.start <= before <= ctx.range.end:
            raise ValueError
        return ctx, before
    except ValueError, KeyError, TypeError:
        raise Rejected("cursor_invalid") from None


def load(
    repo: DiaryRepository, action: str, data: dict[str, object], target: str | None, now: datetime
) -> Snapshot:
    """Материализовать только нужные исходники внутри read-only RR, без расчётов."""
    values: list[m.Measurement] = []
    has_earlier = False
    if action == "measurement":
        value = repo.measurement(target or str(UUID(int=0)))
        values = [value] if value else []
    elif action == "today":
        day = local_today(now, m.TodayRequest.model_validate(data).timezone)
        values = repo.measurements(day, day)
    elif action == "overview":
        request = m.OverviewRequest.model_validate(data)
        if request.end > local_today(now, request.timezone):
            raise Rejected("range_invalid")
        values = repo.measurements(request.start, request.end)
        # Наличие старых записей относится к той же ревизии, без чтения их полей.
        has_earlier = repo.has_before(request.start)
    elif action == "history":
        request_cursor = m.HistoryRequest.model_validate(data)
        ctx, before = history_cursor(request_cursor.cursor, repo.owner)
        dates = repo.dates(ctx.range.start, ctx.range.end, before)
        if dates:
            # Дополнительный день нужен лишь для next_cursor; его поля не входят в ответ.
            values = repo.measurements(dates[-1], dates[0])
    settings, last_personal_pef = repo.settings()
    return Snapshot(repo.owner, settings, values, last_personal_pef, has_earlier)
