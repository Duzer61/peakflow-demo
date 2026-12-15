"""Скользящие окна PostgreSQL под одинаково упорядоченными блокировками."""

from copy import copy
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

from peakflow.auth.email import canonical_email
from peakflow.auth.limits import (
    CODE_MAIL_WINDOW,
    PASSWORD_BACKOFF_MAX_EXPONENT,
    PASSWORD_BACKOFF_MAX_SECONDS,
    PASSWORD_BACKOFF_THRESHOLD,
    PASSWORD_CHECK_WINDOWS,
    PASSWORD_FAILURE_WINDOW,
    RATE_SUBJECT_IDLE_TTL,
)
from peakflow.db.queries import Queries
from peakflow.errors import Rejected
from peakflow.security.primitives import mac


class Rates:
    """
    Применять точные PG-окна к HMAC-субъектам в транзакции сценария.

    Экземпляр хранит Queries, момент и уже заблокированный набор subjects;
    commit/rollback принадлежат вызывающему сценарию, открытые адреса/IP в БД не пишутся.
    """

    def __init__(self, repo: Queries, now: datetime, subjects: list[tuple[str, str]]) -> None:
        """
        Создать отсутствующие HMAC-субъекты и взять их FOR UPDATE по bytes.

        Делает INSERT ON CONFLICT/SELECT через Queries, требует транзакцию
        до блокировки browser/account. Дедупликация и единый порядок нужны
        всем конкурентным запросам, а не только одному виду auth-сценария.
        """
        self.repo, self.now = repo, now
        self.subjects = sorted(
            {(mac("subject", kind + ":" + value), kind) for kind, value in subjects}
        )
        # Сортировка включает и INSERT: конфликт уникальности тоже может ждать чужую строку.
        for key, kind in self.subjects:
            repo.execute(
                "INSERT INTO rate_subjects (subject_hash,kind,expires_at) "
                "VALUES (:key,:kind,:expiry) ON CONFLICT DO NOTHING",
                key=key,
                kind=kind,
                expiry=now + RATE_SUBJECT_IDLE_TTL,
            )
            repo.one(
                "SELECT subject_hash FROM rate_subjects WHERE subject_hash=:key FOR UPDATE", key=key
            )

    def for_address(self, address_key: str) -> Rates:
        """
        Вернуть представление для одного уже заблокированного адреса.

        Копия использует те же Queries/транзакцию и общие IP/account subjects,
        новых locks не берёт. Если адрес изменился после предварительного чтения,
        отклоняет сценарий вместо захвата строки с нарушением порядка.
        """
        result = copy(self)
        key = mac("subject", "address:" + address_key)
        result.subjects = [
            (value, kind) for value, kind in self.subjects if kind != "address" or value == key
        ]
        if (key, "address") not in result.subjects:
            raise Rejected("flow_state_changed")
        return result

    def check(self, action: str, limits: dict[str, tuple[int, int]]) -> None:
        """
        Проверить окна по всем указанным видам субъектов без записи событий.

        При превышении выбрасывает rate_limited с временем ожидания.
        Сам факт попытки записывается отдельно record в той же транзакции.
        """
        for key, kind in self.subjects:
            if kind not in limits:
                continue
            limit, seconds = limits[kind]
            row = self.repo.one(
                "SELECT count(*) AS n, min(occurred_at) AS first "
                "FROM rate_events WHERE subject_hash=:key AND action=:action "
                "AND occurred_at>:after",
                key=key,
                action=action,
                after=self.now - timedelta(seconds=seconds),
            )
            assert row is not None
            if row["n"] >= limit:
                raise Rejected(
                    "rate_limited",
                    max(
                        1,
                        int((row["first"] + timedelta(seconds=seconds) - self.now).total_seconds())
                        + 1,
                    ),
                )

    def record(self, action: str, kinds: set[str]) -> None:
        """
        Добавить события и отодвинуть уборку субъектов, без собственного commit.

        Сохранение при отказе зависит от границы вызывающей транзакции:
        AuthService выносит persist-исключение за её with.
        """
        for key, kind in self.subjects:
            if kind in kinds:
                self.repo.execute(
                    "INSERT INTO rate_events (id,subject_hash,action,occurred_at) "
                    "VALUES (:id,:key,:action,:now)",
                    id=uuid4(),
                    key=key,
                    action=action,
                    now=self.now,
                )
                self.repo.execute(
                    "UPDATE rate_subjects SET expires_at=:expiry WHERE subject_hash=:key",
                    key=key,
                    expiry=self.now + RATE_SUBJECT_IDLE_TTL,
                )

    def password_budget(self) -> None:
        """Пауза адреса и предел IP резервируются до Argon2."""
        for key, kind in self.subjects:
            if kind == "address":
                row = self.repo.one(
                    "SELECT blocked_until FROM rate_subjects WHERE subject_hash=:key", key=key
                )
                if row and row["blocked_until"] and row["blocked_until"] > self.now:
                    raise Rejected(
                        "rate_limited",
                        max(1, int((row["blocked_until"] - self.now).total_seconds()) + 1),
                    )
        for window in PASSWORD_CHECK_WINDOWS:
            self.check("password_check", window)
        self.record("password_check", {"ip"})

    def password_result(self, success: bool) -> None:
        """
        Записать результат проверки пароля выбранного адреса.

        Успех обнуляет парольный счётчик, ошибка наращивает паузу в исходном
        окне. password_budget должен быть проверен раньше: отклонённая в паузе
        попытка сюда не доходит и не продлевает блокировку. Commit у сценария.
        """
        for key, kind in self.subjects:
            if kind != "address":
                continue
            row = self.repo.one("SELECT * FROM rate_subjects WHERE subject_hash=:key", key=key)
            assert row is not None
            start = row["password_window_at"]
            count = (
                row["password_failures"]
                if start and start > self.now - PASSWORD_FAILURE_WINDOW
                else 0
            )
            count = 0 if success else count + 1
            delay = 0
            if count >= PASSWORD_BACKOFF_THRESHOLD:
                exponent = min(count - PASSWORD_BACKOFF_THRESHOLD, PASSWORD_BACKOFF_MAX_EXPONENT)
                delay = min(PASSWORD_BACKOFF_MAX_SECONDS, 2**exponent)
            self.repo.execute(
                "UPDATE rate_subjects SET password_failures=:n, "
                "password_window_at=:start, blocked_until=:until "
                "WHERE subject_hash=:key",
                n=count,
                start=start
                if start and start > self.now - PASSWORD_FAILURE_WINDOW and count
                else self.now,
                until=self.now + timedelta(seconds=delay),
                key=key,
            )

    def mail_budget(self) -> None:
        """Каждый получатель расходует собственный и общие бюджеты."""
        self.check("code_mail", CODE_MAIL_WINDOW)


def collect_subjects(
    repo: Queries,
    data: dict[str, Any],
    target: str | None,
    cookies: dict[str, str],
    ip: str,
) -> list[tuple[str, str]]:
    """
    Прочитать возможные субъекты квот до получения упорядоченных locks.

    Это предварительный SQL-снимок, а не проверка прав. После блокировок
    Context/Flows и Rates.for_address проверяют доступ и соответствие
    актуального адреса уже заблокированным субъектам.
    """
    from peakflow.security.primitives import digest

    subjects = [("ip", ip)]
    for field in ("email", "new_email"):
        if field in data:
            try:
                subjects.append(("address", canonical_email(data[field])[1]))
            except ValueError:
                raise Rejected("validation_failed") from None
    if target:
        flow = repo.one(
            "SELECT * FROM auth_flows WHERE id=:id AND browser_id IN "
            "(SELECT id FROM browser_contexts WHERE token_hash=:hash)",
            id=target,
            hash=digest(cookies.get("browser", "")),
        )
        if flow:
            for field in ("email_key", "new_email_key"):
                if flow[field]:
                    subjects.append(("address", flow[field]))
            if flow["account_id"]:
                subjects.append(("account", str(flow["account_id"])))
    account = repo.one(
        "SELECT a.* FROM accounts a JOIN sessions s ON s.account_id=a.id WHERE s.token_hash=:hash",
        hash=digest(cookies.get("session", "")),
    )
    if account:
        subjects.extend([("account", str(account["id"])), ("address", account["email_key"])])
    return subjects
