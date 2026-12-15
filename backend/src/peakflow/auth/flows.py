"""Ограниченные процессы; каждый код принадлежит конкретному pending-состоянию."""

import hmac
import secrets
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import RowMapping

from peakflow.auth.context import Context
from peakflow.auth.email import has_ascii_local_part
from peakflow.auth.limits import (
    ACTIVE_FLOW_LIMIT,
    ACTIVE_FLOW_RETRY_SECONDS,
    ACTIVE_FLOW_STEPS,
    CODE_CHECK_WINDOW,
    CODE_FAILURE_WINDOW,
    CODE_RECIPIENTS,
    FLOW_STATUS_TTL,
    FLOW_TTL,
    OTP_DIGITS,
    OTP_MAX_FAILURES,
    OTP_RESEND_DELAY,
    OTP_TTL,
    RECOVERY_GRANT_TTL,
    CodeRecipient,
    FlowPurpose,
    FlowStep,
)
from peakflow.auth.mail import cancel_codes, code_template, enqueue
from peakflow.auth.rates import Rates
from peakflow.auth.registration import DOCUMENT_VERSIONS, has_current_documents
from peakflow.db.queries import Queries
from peakflow.errors import Rejected
from peakflow.security.primitives import auth_key_id, digest, mac, token

OTP_VERIFIER_PURPOSE = "otp"
SUPPRESSED_OTP_PURPOSE = "suppressed-registration-otp"


def finish_flow(repo: Queries, now: datetime, flow: RowMapping, state: FlowStep) -> None:
    """
    Завершить flow, удалить коды и отменить кодовые письма в общей транзакции.

    Вызывающий сценарий уже выбрал/заблокировал flow. Для expired час статуса
    отсчитывается от исходного срока, иначе от now. Security-notices остаются;
    отдельного commit и продления действующих полномочий здесь нет.
    """
    repo.execute(
        "UPDATE auth_flows SET state=:state, email=NULL,email_key=NULL,"
        "new_email=NULL,new_email_key=NULL,pending_password_hash=NULL,"
        "pending_name=NULL,grant_hash=NULL,grant_expires_at=NULL,"
        "terms_version=NULL,privacy_version=NULL,consent_version=NULL,"
        "completed_at=:now,status_until=:until WHERE id=:id",
        state=state,
        now=now,
        until=(flow["expires_at"] if state == "expired" else now) + FLOW_STATUS_TTL,
        id=flow["id"],
    )
    repo.execute("DELETE FROM auth_codes WHERE flow_id=:id", id=flow["id"])
    cancel_codes(repo, now, flow["id"])


class Flows:
    """Работа внутри транзакции сценария после общих блокировок."""

    def __init__(self, ctx: Context, rates: Rates) -> None:
        """Использовать уже загруженный Context и заблокированные Rates без нового SQL."""
        self.ctx, self.rates = ctx, rates
        self.repo, self.now = ctx.repo, ctx.now

    def get(self, identity: str, live: bool = False) -> RowMapping:
        """
        Прочитать собственный flow под lock и проверить доступ/срок.

        Требует browser; для смены почты также действующую сессию владельца.
        Может очистить истёкший flow через finish даже при чтении статуса.
        live дополнительно отвергает финальный шаг. Все записи остаются
        в транзакции вызывающего сервиса и подчиняются её commit/rollback.
        """
        assert self.ctx.browser is not None
        row = self.repo.one(
            "SELECT * FROM auth_flows WHERE id=:id AND browser_id=:browser "
            "AND status_until>:now FOR UPDATE",
            id=identity,
            browser=self.ctx.browser["id"],
            now=self.now,
        )
        if not row:
            raise Rejected("resource_not_found")
        if row["purpose"] == "email_change":
            self.ctx.require_account()
            assert self.ctx.account is not None
            if row["account_id"] != self.ctx.account["id"]:
                raise Rejected("resource_not_found")
        if row["state"] in ACTIVE_FLOW_STEPS and self._expired(row):
            self.finish(row, "expired")
            row = self.repo.one("SELECT * FROM auth_flows WHERE id=:id", id=identity)
            assert row is not None
        if live and row["state"] not in ACTIVE_FLOW_STEPS:
            raise Rejected("flow_expired" if row["state"] == "expired" else "flow_state_changed")
        return row

    def _expired(self, flow: RowMapping) -> bool:
        """Старая регистрация без действующих редакций требует новой формы."""
        return flow["expires_at"] <= self.now or (
            flow["purpose"] == "registration" and not has_current_documents(flow)
        )

    def state(self, identity: str) -> dict[str, Any]:
        """Не возвращать verifier, пароль, grant или исходный код."""
        flow = self.get(identity)
        codes = {r: None for r in CODE_RECIPIENTS}
        for code in self.repo.rows("SELECT * FROM auth_codes WHERE flow_id=:id", id=identity):
            if code["consumed_at"] is None:
                codes[code["recipient"]] = {  # type: ignore[assignment]
                    "expires_at": code["expires_at"].isoformat(),
                    "resend_at": code["resend_at"].isoformat(),
                }
        return {
            "id": identity,
            "purpose": flow["purpose"],
            "step": flow["state"],
            "email": flow["email"],
            "new_email": flow["new_email"],
            "old_confirmed": flow["old_confirmed_at"] is not None,
            "new_confirmed": flow["new_confirmed_at"] is not None,
            "expires_at": flow["expires_at"].isoformat(),
            "codes": codes,
            "grant_expires_at": flow["grant_expires_at"].isoformat()
            if flow["grant_expires_at"]
            else None,
        }

    def finish(self, flow: RowMapping, state: FlowStep) -> None:
        """Очистить финальный flow в транзакции сценария."""
        finish_flow(self.repo, self.now, flow, state)

    def address_rates(self, address_key: str) -> Rates:
        """Использовать подмножество заранее заблокированных субъектов."""
        return self.rates.for_address(address_key)

    def _registration_address_taken(self, key: str) -> bool:
        """Проверить активного владельца нормализованного адреса под rate lock."""
        return (
            self.repo.one(
                "SELECT id FROM accounts WHERE email_key=:key AND deleted_at IS NULL",
                key=key,
            )
            is not None
        )

    def issue(self, flow: RowMapping, recipient: CodeRecipient) -> None:
        """
        Выдать код получателю уже допущенного живого flow в общей транзакции.

        Проверяет cooldown и квоты под заранее взятыми subject locks, отменяет
        прежнее кодовое письмо и заменяет verifier/generation. Общий deadline
        и общие ошибки не сбрасывает. Восстановление без владельца и регистрация
        на занятый адрес сохраняют сроки и бюджеты, пропуская почтовое поручение.
        Неподдерживаемый адрес восстановления получает такой же нейтральный шаг.
        """
        address = flow["new_email"] if recipient == "new" else flow["email"]
        key = flow["new_email_key"] if recipient == "new" else flow["email_key"]
        deliverable = has_ascii_local_part(address)
        # Заявка, открытая до смены политики, ещё может содержать старый адрес.
        if not deliverable and flow["purpose"] != "recovery":
            raise Rejected("email_unavailable")
        rate = self.address_rates(key)
        # Пять писем — бюджет инициирующего аккаунта, а не владельца recovery-адреса.
        account_key = (
            mac("subject", "account:" + str(self.ctx.account["id"])) if self.ctx.account else None
        )
        rate.subjects = [
            (value, kind)
            for value, kind in rate.subjects
            if kind != "account" or value == account_key
        ]
        rate.mail_budget()
        old = self.repo.one(
            "SELECT * FROM auth_codes WHERE flow_id=:id AND recipient=:r",
            id=flow["id"],
            r=recipient,
        )
        if old and old["resend_at"] > self.now:
            raise Rejected(
                "rate_limited", max(1, int((old["resend_at"] - self.now).total_seconds()) + 1)
            )
        # Новое поколение обнуляет лишь ошибки этого кода; общие rate_events остаются.
        generation = old["generation"] + 1 if old else 1
        otp = f"{secrets.randbelow(10**OTP_DIGITS):0{OTP_DIGITS}d}"
        registration_taken = flow["purpose"] == "registration" and self._registration_address_taken(
            key
        )
        recovery_without_owner = flow["purpose"] == "recovery" and flow["account_id"] is None
        send_mail = deliverable and not (registration_taken or recovery_without_owner)
        # Код без письма не должен подойти, даже если адрес позже освободится.
        verifier_purpose = OTP_VERIFIER_PURPOSE if send_mail else SUPPRESSED_OTP_PURPOSE
        verifier = mac(verifier_purpose, f"{flow['id']}:{recipient}:{generation}:{otp}")
        cancel_codes(self.repo, self.now, flow["id"], recipient)
        self.repo.execute(
            "INSERT INTO auth_codes (flow_id,recipient,generation,verifier,key_id,"
            "issued_at,expires_at,resend_at) VALUES (:id,:r,:g,:v,:key_id,"
            ":now,:expiry,:resend) ON CONFLICT (flow_id,recipient) DO UPDATE SET "
            "generation=:g,verifier=:v,failures=0,issued_at=:now,expires_at=:expiry,"
            "resend_at=:resend,consumed_at=NULL",
            id=flow["id"],
            r=recipient,
            g=generation,
            v=verifier,
            key_id=auth_key_id(),
            now=self.now,
            expiry=min(self.now + OTP_TTL, flow["expires_at"]),
            resend=self.now + OTP_RESEND_DELAY,
        )
        rate.record("code_mail", {"address", "ip", "account"})
        if send_mail:
            enqueue(
                self.repo,
                self.now,
                address,
                flow["account_id"],
                flow["id"],
                recipient,
                generation,
                otp,
                template=code_template(flow["purpose"], recipient),
            )

    def start(
        self,
        purpose: FlowPurpose,
        data: dict[str, Any],
        address: str,
        key: str,
        pending_password_hash: str | None,
    ) -> UUID:
        """
        Создать отдельный flow и первоначальные коды в транзакции сценария.

        Context уже подтвердил browser/CSRF/permit; сервис проверил капчу
        и при необходимости пароль. Адрес и ключ уже канонизированы. Под browser
        lock ограничивает назначения по вкладкам; pending hash остаётся в заявке.
        Recovery без владельца имеет тот же публичный шаг, но не отправляет mail.
        """
        assert self.ctx.browser is not None
        browser = self.ctx.browser["id"]
        active = self.repo.rows(
            "SELECT * FROM auth_flows WHERE browser_id=:browser "
            "AND purpose=:purpose AND state = ANY(:steps) "
            "FOR UPDATE",
            browser=browser,
            purpose=purpose,
            steps=list(ACTIVE_FLOW_STEPS),
        )
        live = []
        for flow in active:
            if self._expired(flow):
                self.finish(flow, "expired")
            else:
                live.append(flow)
        if any(str(f["tab_id"]) == str(data["tab_id"]) for f in live):
            raise Rejected("flow_state_changed")
        if len(live) >= ACTIVE_FLOW_LIMIT:
            raise Rejected("flow_limit", ACTIVE_FLOW_RETRY_SECONDS)
        owner = (
            self.repo.one(
                "SELECT * FROM accounts WHERE email_key=:key AND deleted_at IS NULL FOR UPDATE",
                key=key,
            )
            if purpose == "recovery"
            else self.ctx.account
        )
        identity = uuid4()
        expiry = self.now + FLOW_TTL[purpose]
        # Допуск уже сверил отметки и те же редакции. created_at фиксирует
        # серверный момент приёма формы до отдельной проверки OTP.
        versions = {
            key: value if purpose == "registration" else None
            for key, value in DOCUMENT_VERSIONS.items()
        }
        self.repo.execute(
            "INSERT INTO auth_flows "
            "(id,browser_id,tab_id,account_id,purpose,security_revision,email,email_key,"
            "new_email,new_email_key,pending_password_hash,pending_name,created_at,"
            "expires_at,status_until,terms_version,privacy_version,consent_version) "
            "VALUES (:id,:browser,:tab,:account,:purpose,:security,:email,:key,:new,"
            ":new_key,:hash,:name,:now,:expiry,:status,:terms_version,:privacy_version,"
            ":consent_version)",
            id=identity,
            browser=browser,
            tab=data["tab_id"],
            account=owner["id"] if owner else None,
            purpose=purpose,
            security=owner["security_revision"] if owner else None,
            email=owner["email"] if purpose == "email_change" and owner else address,
            key=owner["email_key"] if purpose == "email_change" and owner else key,
            new=address if purpose == "email_change" else None,
            new_key=key if purpose == "email_change" else None,
            hash=pending_password_hash,
            name=data.get("name"),
            now=self.now,
            expiry=expiry,
            status=expiry + FLOW_STATUS_TTL,
            **versions,
        )
        flow = self.get(str(identity), True)
        self.issue(flow, "old" if purpose == "email_change" else "primary")
        if purpose == "email_change":
            self.issue(flow, "new")
        return identity

    def verify(self, flow: RowMapping, data: dict[str, Any]) -> None:
        """
        Проверить и потребить код живого flow под блокировками сценария.

        Неверный код записывает локальную ошибку и общие бюджеты, затем бросает
        Rejected(persist=True): commit обязан сделать handle. Успех регистрации
        создаёт account/session, recovery выдаёт лишь ограниченный шаг пароля,
        смена почты завершается после обеих сторон. Receipt пишет вызывающий сервис.
        """
        if flow["state"] != "code":
            raise Rejected("flow_state_changed")
        recipient = data["recipient"]
        self._check_code(flow, recipient, data["code"])
        if flow["purpose"] == "registration":
            self._complete_registration(flow)
        elif flow["purpose"] == "recovery":
            self._authorize_recovery(flow)
        else:
            self._confirm_email_change(flow, recipient)

    def _check_code(self, flow: RowMapping, recipient: CodeRecipient, value: str) -> None:
        """
        Заблокировать и проверить код. Переход по назначению выполняет вызывающий метод.

        Неверная попытка изменяет локальный счётчик и общие бюджеты.
        Rejected(persist=True) оставляет commit владельцу транзакции.
        """
        code = self.repo.one(
            "SELECT * FROM auth_codes WHERE flow_id=:id AND recipient=:r FOR UPDATE",
            id=flow["id"],
            r=recipient,
        )
        if not code or code["consumed_at"] is not None:
            raise Rejected("code_invalid")
        if code["expires_at"] <= self.now or code["failures"] >= OTP_MAX_FAILURES:
            raise Rejected("code_expired")
        key = flow["new_email_key"] if recipient == "new" else flow["email_key"]
        rates = self.address_rates(key)
        rates.check("code_check", CODE_CHECK_WINDOW)
        rates.check("code_failure", CODE_FAILURE_WINDOW)
        rates.record("code_check", {"ip"})
        valid = code["key_id"] == auth_key_id() and hmac.compare_digest(
            bytes(code["verifier"]),
            mac(OTP_VERIFIER_PURPOSE, f"{flow['id']}:{recipient}:{code['generation']}:{value}"),
        )
        # Даже случайное совпадение OTP fake recovery не даёт права создать аккаунт/вход.
        if not valid or (flow["purpose"] == "recovery" and flow["account_id"] is None):
            self.repo.execute(
                "UPDATE auth_codes SET failures=failures+1 WHERE flow_id=:id AND recipient=:r",
                id=flow["id"],
                r=recipient,
            )
            rates.record("code_failure", {"address", "account"})
            raise Rejected("code_invalid", persist=True)

    def _complete_registration(self, flow: RowMapping) -> None:
        """Атомарно создать аккаунт с подтверждением из заявки и выпустить сессию."""
        # Другой сценарий мог занять адрес после выдачи пригодного кода.
        if not has_ascii_local_part(flow["email"]) or self._registration_address_taken(
            flow["email_key"]
        ):
            raise Rejected("email_unavailable")
        owner = uuid4()
        self.repo.execute(
            "INSERT INTO accounts (id,email,email_key,password_hash,name,created_at,"
            "terms_version,privacy_version,consent_version,registration_accepted_at) "
            "VALUES (:id,:email,:key,:hash,:name,:now,:terms_version,:privacy_version,"
            ":consent_version,:accepted_at)",
            id=owner,
            email=flow["email"],
            key=flow["email_key"],
            hash=flow["pending_password_hash"],
            name=flow["pending_name"],
            now=self.now,
            accepted_at=flow["created_at"],
            **{key: flow[key] for key in DOCUMENT_VERSIONS},
        )
        self.repo.execute("INSERT INTO comparison_settings (account_id) VALUES (:id)", id=owner)
        self.finish(flow, "completed")
        self.ctx.new_session(owner)

    def _authorize_recovery(self, flow: RowMapping) -> None:
        """Потребить код и выдать ограниченный шаг смены пароля в той же транзакции."""
        self.repo.execute(
            "UPDATE auth_codes SET consumed_at=:now,verifier=decode('','hex') WHERE flow_id=:id",
            now=self.now,
            id=flow["id"],
        )
        expiry = self.now + RECOVERY_GRANT_TTL
        self.repo.execute(
            "UPDATE auth_flows SET state='new_password',grant_hash=:hash,"
            "grant_expires_at=:expiry,expires_at=:expiry,status_until=:status "
            "WHERE id=:id",
            hash=digest(token()),
            expiry=expiry,
            status=expiry + FLOW_STATUS_TTL,
            id=flow["id"],
        )
        cancel_codes(self.repo, self.now, flow["id"])

    def _confirm_email_change(self, flow: RowMapping, recipient: CodeRecipient) -> None:
        """
        Потребить код одной стороны и завершить смену после двух подтверждений.

        Под теми же блокировками сверить владельца и доступность адреса,
        отозвать прежний доступ и поставить оба уведомления.
        """
        if (
            self.ctx.account is None
            or flow["security_revision"] != self.ctx.account["security_revision"]
        ):
            raise Rejected("flow_expired")
        # Код, выданный до выпуска, не должен закрепить новый недоставляемый адрес.
        if not has_ascii_local_part(flow["new_email"]):
            raise Rejected("email_unavailable")
        if recipient == "new" and self.repo.one(
            "SELECT id FROM accounts WHERE email_key=:key AND deleted_at IS NULL AND id<>:id",
            key=flow["new_email_key"],
            id=flow["account_id"],
        ):
            raise Rejected("email_unavailable")
        column = "old_confirmed_at" if recipient == "old" else "new_confirmed_at"
        self.repo.execute(
            f"UPDATE auth_flows SET {column}=:now WHERE id=:id", now=self.now, id=flow["id"]
        )
        self.repo.execute(
            "UPDATE auth_codes SET consumed_at=:now,verifier=decode('','hex') "
            "WHERE flow_id=:id AND recipient=:r",
            now=self.now,
            id=flow["id"],
            r=recipient,
        )
        changed = self.get(str(flow["id"]), True)
        if changed["old_confirmed_at"] and changed["new_confirmed_at"]:
            if self.repo.one(
                "SELECT id FROM accounts WHERE email_key=:key AND deleted_at IS NULL AND id<>:id",
                key=flow["new_email_key"],
                id=flow["account_id"],
            ):
                raise Rejected("email_unavailable")
            self.repo.execute(
                "UPDATE accounts SET email=:email,email_key=:key,email_revision=email_revision+1,"
                "profile_revision=profile_revision+1 WHERE id=:id",
                email=flow["new_email"],
                key=flow["new_email_key"],
                id=flow["account_id"],
            )
            self.security_change(flow["account_id"], str(flow["id"]))
            for address in (flow["email"], flow["new_email"]):
                enqueue(self.repo, self.now, address, flow["account_id"], template="email_changed")

    def security_change(self, owner: Any, completed_flow: str | None = None) -> None:
        """
        Отозвать прежние полномочия владельца и создать свежую текущую сессию.

        Вызывается после доказанной смены безопасности под account/browser locks.
        Повышение security_revision, отзыв sessions, завершение/отмена flows
        и новая session входят в транзакцию сценария. Кодовые письма отменяются
        через finish; security-notices остаются и создаются вызывающей операцией.
        """
        self.repo.execute(
            "UPDATE accounts SET security_revision=security_revision+1 WHERE id=:id", id=owner
        )
        self.repo.execute(
            "UPDATE sessions SET revoked_at=:now WHERE account_id=:id AND revoked_at IS NULL",
            now=self.now,
            id=owner,
        )
        for flow in self.repo.rows(
            "SELECT * FROM auth_flows WHERE account_id=:id AND state = ANY(:steps) FOR UPDATE",
            id=owner,
            steps=list(ACTIVE_FLOW_STEPS),
        ):
            self.finish(flow, "completed" if str(flow["id"]) == completed_flow else "cancelled")
        self.ctx.new_session(owner)
