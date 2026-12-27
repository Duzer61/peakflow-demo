"""Снимки показателей, карточек и журнала в транзакции проверенного доступа."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import RowMapping

from peakflow.activity.limits import DEFAULT_PERIOD, ActivityPeriod, window_start
from peakflow.admin.limits import JOURNAL_TTL
from peakflow.contract.admin import AdminUsersQuery
from peakflow.db.queries import Queries
from peakflow.errors import Rejected

# Страницы API ограничивают размер ответов, дополнительная строка проверяет продолжение.
PAGE_SIZE = 25
USER_FIELDS = (
    "a.id,a.email,true AS email_verified,a.created_at,a.last_login_at,a.activity_at,a.role,"
    "(SELECT count(*) FROM measurements m WHERE m.account_id=a.id) AS measurements"
)
EVENT_WINDOW = "NOT cancelled AND occurred_at BETWEEN :start AND :now"
# Порядок следует уровню доступа и одинаков во всех локалях.
ROLE_ORDER = "array_position(ARRAY['user','admin','owner'],a.role)"
MAIL_COUNTS = ("total", "pending", "accepted", "failed", "unknown", "skipped")
JOURNAL_FIELDS = (
    "id,occurred_at,kind,source,actor_id,target_id,old_role,new_role,pdf_exempt,"
    + ",".join(MAIL_COUNTS)
)


def account_card(
    q: Queries, identity: UUID, now: datetime, period: ActivityPeriod
) -> dict[str, object]:
    """Вернуть живую карточку и агрегаты выбранного окна."""
    row = q.one(
        f"SELECT {USER_FIELDS},a.report_quota_exempt FROM accounts a "
        "WHERE a.id=:id AND a.deleted_at IS NULL",
        id=identity,
    )
    if row is None:
        raise Rejected("resource_not_found")
    activity = q.one(
        "SELECT count(*) FILTER (WHERE kind='measurement_create') AS measurements_added,"
        "count(*) FILTER (WHERE kind='measurement_update') AS measurements_updated,"
        "count(*) FILTER (WHERE kind='measurement_delete') AS measurements_deleted,"
        "count(*) FILTER (WHERE kind='report_ready') AS reports_ready "
        f"FROM activity_events WHERE account_id=:id AND {EVENT_WINDOW}",
        id=identity,
        start=window_start(now, period),
        now=now,
    )
    assert activity is not None
    latest = q.one(
        f"SELECT {JOURNAL_FIELDS} FROM admin_journal "
        "WHERE kind='single_mail' AND target_id=:id AND occurred_at>:cutoff "
        "ORDER BY occurred_at DESC,id DESC LIMIT 1",
        id=identity,
        cutoff=now - JOURNAL_TTL,
    )
    return {**row, **activity, "last_mail": journal_entry(latest) if latest else None}


def search_id(value: str) -> UUID | None:
    """Распознать только полное каноническое представление ID."""
    try:
        identity = UUID(value)
    except ValueError:
        return None
    return identity if str(identity) == value.lower() else None


def users(q: Queries, query: AdminUsersQuery, now: datetime) -> dict[str, object]:
    """Применить поиск, фильтр и порядок по счётчикам до разбиения на страницы."""
    search = query.search.strip()
    order = ROLE_ORDER if query.sort == "role" else query.sort
    rows = q.rows(
        f"SELECT {USER_FIELDS}, (SELECT count(*) FROM activity_events "
        f"WHERE account_id=a.id AND kind='measurement_create' AND {EVENT_WINDOW}) "
        "AS measurements_added FROM accounts a WHERE a.deleted_at IS NULL "
        "AND (:search='' OR strpos(a.email_key,:search)>0 OR a.id=:id) "
        "AND (NOT :quota_exempt_only OR a.report_quota_exempt) "
        f"ORDER BY {order} {query.direction} NULLS LAST,a.id "
        "LIMIT :limit OFFSET :offset",
        search=search.casefold(),
        id=search_id(search),
        quota_exempt_only=query.quota_exempt_only,
        start=window_start(now, query.period_days),
        now=now,
        limit=PAGE_SIZE + 1,
        offset=(query.page - 1) * PAGE_SIZE,
    )
    return {"users": [dict(row) for row in rows[:PAGE_SIZE]], "has_next": len(rows) > PAGE_SIZE}


def journal_entry(row: RowMapping) -> dict[str, object]:
    """Отделить почтовый результат от полей изменения роли или PDF-права."""
    values = dict(row)
    counts = {key: values.pop(key) for key in MAIL_COUNTS}
    return {**values, "mail": counts if counts["total"] is not None else None}


def journal(q: Queries, now: datetime, page: int) -> dict[str, object]:
    """Ограничить окно даже при временно остановленной фоновой очистке."""
    rows = q.rows(
        f"SELECT {JOURNAL_FIELDS} FROM admin_journal WHERE occurred_at>:cutoff "
        "ORDER BY occurred_at DESC,id DESC LIMIT :limit OFFSET :offset",
        cutoff=now - JOURNAL_TTL,
        limit=PAGE_SIZE + 1,
        offset=(page - 1) * PAGE_SIZE,
    )
    return {
        "entries": [journal_entry(row) for row in rows[:PAGE_SIZE]],
        "has_next": len(rows) > PAGE_SIZE,
    }


def overview(q: Queries, now: datetime, period: ActivityPeriod) -> dict[str, object]:
    """Считать живые аккаунты и сохранить прежние поля семидневных входов."""
    login_start = window_start(now, DEFAULT_PERIOD)
    totals = q.one(
        "SELECT count(*) AS total, "
        "count(*) FILTER (WHERE created_at BETWEEN :start AND :now) AS registrations, "
        "count(*) FILTER (WHERE last_login_at BETWEEN :login_start AND :now) AS logins, "
        "count(*) FILTER (WHERE EXISTS (SELECT 1 FROM activity_events "
        f"WHERE account_id=a.id AND {EVENT_WINDOW})) AS active_users "
        "FROM accounts a WHERE deleted_at IS NULL",
        start=window_start(now, period),
        login_start=login_start,
        now=now,
    )
    settings = q.one("SELECT login_tracking_started_at FROM admin_settings")
    assert totals is not None and settings is not None
    broadcast = q.one(
        f"SELECT {JOURNAL_FIELDS} FROM admin_journal "
        "WHERE kind='broadcast' AND occurred_at>:cutoff "
        "ORDER BY occurred_at DESC,id DESC LIMIT 1",
        cutoff=now - JOURNAL_TTL,
    )
    tracking_started = settings["login_tracking_started_at"]
    captcha = q.one("SELECT successful FROM captcha_usage")
    assert captcha is not None
    return {
        **totals,
        "tracking_started_at": tracking_started if tracking_started > login_start else None,
        "broadcast": journal_entry(broadcast) if broadcast else None,
        "captcha_successful": captcha["successful"],
    }


def mail_result(q: Queries, identity: UUID, now: datetime) -> RowMapping | None:
    """Найти текущий результат или исторический итог отправки по ID операции."""
    return q.one(
        f"SELECT {JOURNAL_FIELDS} FROM admin_journal "
        "WHERE id=:id AND total IS NOT NULL AND occurred_at>:cutoff",
        id=identity,
        cutoff=now - JOURNAL_TTL,
    )
