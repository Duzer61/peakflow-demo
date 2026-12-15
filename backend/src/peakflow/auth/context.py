"""Browser/session и блокирующая проверка доступа; исходные cookie не сохраняются."""

from datetime import datetime
from typing import Any
from uuid import uuid4

from peakflow.accounts.roles import AdminRole, active_role
from peakflow.auth.limits import BROWSER_TTL, SESSION_ABSOLUTE_TTL, SESSION_IDLE_TTL
from peakflow.db.queries import Queries
from peakflow.errors import Rejected
from peakflow.security.primitives import digest, mac, token


class Context:
    """
    Держать проверенные строки browser/account/session одной транзакции.

    Не владеет commit или Session. Cookie в памяти предназначены только
    для текущего HTTP-ответа; исходные токены в БД заменены проверочными хешами.
    """

    def __init__(
        self,
        repo: Queries,
        cookies: dict[str, str],
        now: datetime,
        account_ids: list[Any] | None = None,
        *,
        allow_rebind: bool = False,
    ) -> None:
        """
        Загрузить и заблокировать контекст через переданный Queries.

        Вызывается внутри транзакции после locks субъектов квот. Выполняет
        SELECT/FOR UPDATE: browser, accounts по UUID, затем session. Проверяет
        отзыв/сроки/security_revision. allow_rebind разрешает поиск по сильной
        session-cookie независимо от прежнего browser только для GET session;
        сам перенос связи выполняется позднее в probe.
        """
        self.repo, self.now = repo, now
        self.cookies: dict[str, str] = {}
        self.raw_browser = cookies.get("browser", "")
        self.browser = repo.one(
            "SELECT * FROM browser_contexts WHERE token_hash=:hash AND expires_at>:now FOR UPDATE",
            hash=digest(self.raw_browser),
            now=now,
        )
        self.account = None
        self.session = None
        if self.browser or allow_rebind:
            # Browser уже заблокирован; accounts перед sessions.
            owner = repo.one(
                "SELECT account_id FROM sessions WHERE token_hash=:hash "
                + ("" if allow_rebind else "AND browser_id=:browser"),
                hash=digest(cookies.get("session", "")),
                browser=self.browser["id"] if self.browser else None,
            )
            related = {str(value) for value in (account_ids or [])}
            if owner:
                related.add(str(owner["account_id"]))
            for identity in sorted(related):
                repo.one("SELECT id FROM accounts WHERE id=:id FOR UPDATE", id=identity)
            if owner:
                account = repo.one(
                    "SELECT * FROM accounts WHERE id=:id FOR UPDATE", id=owner["account_id"]
                )
                session = repo.one(
                    "SELECT * FROM sessions WHERE token_hash=:hash "
                    + ("" if allow_rebind else "AND browser_id=:browser ")
                    + "FOR UPDATE",
                    hash=digest(cookies.get("session", "")),
                    browser=self.browser["id"] if self.browser else None,
                )
                if (
                    account
                    and session
                    and account["deleted_at"] is None
                    and (
                        session["revoked_at"] is None
                        and session["absolute_expires_at"] > now
                        and session["last_activity_at"] + SESSION_IDLE_TTL > now
                        and session["security_revision"] == account["security_revision"]
                    )
                ):
                    self.account, self.session = account, session

    def retime(self, now: datetime) -> None:
        """
        Обновить момент контекста и повторить idle/absolute-проверку сессии.

        При истечении очищает только локальные account/session, без UPDATE
        отзыва в БД. Вызывающий сервис передаёт свежие часы после ожидания locks.
        """
        self.now = now
        if self.session and (
            self.session["absolute_expires_at"] <= now
            or self.session["last_activity_at"] + SESSION_IDLE_TTL <= now
        ):
            self.session, self.account = None, None

    def require_browser(self) -> None:
        """Не заменять утраченный контекст в изменяющем запросе."""
        if self.browser is None:
            raise Rejected("flow_context_lost")

    def require_account(self) -> None:
        """Любое приватное чтение проверяет действующий доступ."""
        if self.account is None:
            raise Rejected("authentication_required")

    def probe(self) -> dict[str, Any]:
        """
        Вернуть профиль/CSRF без продления сроков сессии.

        При отсутствии browser создаёт строку и исходную cookie в текущей
        транзакции. Если конструктор подтвердил сильную session-cookie через
        allow_rebind, переносит только связь с browser; старые flows/permits
        к новому контексту прав не получают. Commit выполняет AuthService.
        """
        if self.browser is None:
            self.raw_browser = token()
            identity = uuid4()
            self.repo.execute(
                "INSERT INTO browser_contexts "
                "(id,token_hash,csrf_hash,created_at,expires_at) "
                "VALUES (:id,:hash,:csrf,:now,:expiry)",
                id=identity,
                hash=digest(self.raw_browser),
                csrf=digest(self.csrf()),
                now=self.now,
                expiry=self.now + BROWSER_TTL,
            )
            self.browser = self.repo.one("SELECT * FROM browser_contexts WHERE id=:id", id=identity)
            self.cookies["browser"] = self.raw_browser
        if self.session and self.browser and self.session["browser_id"] != self.browser["id"]:
            # Сильная session-cookie подтверждена независимо от старого browser-контекста.
            # Меняется только связь; authenticated_at/last_activity_at остаются прежними.
            self.repo.execute(
                "UPDATE sessions SET browser_id=:browser WHERE id=:id",
                browser=self.browser["id"],
                id=self.session["id"],
            )
        return {
            "authenticated": self.account is not None,
            "profile": self.profile() if self.account else None,
            "csrf_token": self.csrf(),
            "admin_role": self.admin_role(),
        }

    def csrf(self) -> str:
        """JS получает только производное значение, не исходный cookie."""
        return mac("csrf", self.raw_browser).hex()

    def profile(self) -> dict[str, Any]:
        """Возвратить только собственный профиль."""
        self.require_account()
        assert self.account is not None
        return {
            "id": str(self.account["id"]),
            "email": self.account["email"],
            "name": self.account["name"],
            "revision": self.account["profile_revision"],
        }

    def admin_role(self) -> AdminRole | None:
        """Сверить назначение аккаунта с версией, активированной сессией."""
        if self.account is None or self.session is None:
            return None
        return active_role(
            self.account["role"], self.account["role_revision"], self.session["admin_role_revision"]
        )

    def new_session(self, account_id: Any, *, explicit_login: bool = False) -> None:
        """
        Создать сессию и cookie после проверки соответствующего сценария auth.

        Требует browser в текущей транзакции. Отзывает только загруженную
        текущую сессию; общий отзыв при смене безопасности выполняется отдельно.
        При явном входе учитывает время и активирует текущее назначение. Автоматическая
        замена переносит лишь уже активное назначение того же аккаунта. Все изменения
        выполняются под account lock без собственного commit.
        """
        assert self.browser is not None
        previous_revision = (
            self.session["admin_role_revision"]
            if self.session and self.session["account_id"] == account_id
            else None
        )
        if self.session:
            self.repo.execute(
                "UPDATE sessions SET revoked_at=:now WHERE id=:id",
                now=self.now,
                id=self.session["id"],
            )
        self.account = self.repo.one(
            "SELECT * FROM accounts WHERE id=:id FOR UPDATE", id=account_id
        )
        assert self.account is not None
        role_revision = self.account["role_revision"]
        if explicit_login:
            self.repo.execute(
                "UPDATE accounts SET last_login_at=greatest(last_login_at,:now) WHERE id=:id",
                now=self.now,
                id=account_id,
            )
        admin_revision = (
            role_revision
            if self.account["role"] != "user"
            and (explicit_login or previous_revision == role_revision)
            else None
        )
        raw, identity = token(), uuid4()
        self.repo.execute(
            "INSERT INTO sessions (id,account_id,browser_id,token_hash,"
            "security_revision,authenticated_at,last_activity_at,absolute_expires_at,"
            "admin_role_revision) "
            "VALUES (:id,:account,:browser,:hash,:revision,:now,:now,:expiry,:admin_revision)",
            admin_revision=admin_revision,
            id=identity,
            account=account_id,
            browser=self.browser["id"],
            hash=digest(raw),
            revision=self.account["security_revision"],
            now=self.now,
            expiry=self.now + SESSION_ABSOLUTE_TTL,
        )
        self.session = self.repo.one("SELECT * FROM sessions WHERE id=:id", id=identity)
        self.cookies["session"] = raw
