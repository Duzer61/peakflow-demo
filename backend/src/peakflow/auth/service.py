"""Сценарии аккаунта с общей транзакцией и проверкой потерянного ответа."""

import hmac
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, RowMapping
from sqlalchemy.orm import Session

from peakflow.accounts.deletion import delete
from peakflow.auth import captcha_policy, flow_actions
from peakflow.auth.access import operation_context
from peakflow.auth.captcha import verify as verify_captcha
from peakflow.auth.context import Context
from peakflow.auth.email import canonical_email, has_ascii_local_part
from peakflow.auth.flows import Flows
from peakflow.auth.limits import FlowPurpose
from peakflow.auth.mail import enqueue
from peakflow.auth.password_attempts import (
    PasswordReservation,
    PreparedPasswords,
    dummy_hash,
    prepare_passwords,
    recheck_password,
    reserve_password,
)
from peakflow.auth.rates import Rates, collect_subjects
from peakflow.auth.registration import require_confirmation
from peakflow.config import Settings, load_settings
from peakflow.db.queries import SERVICE_CONTROL_ID, Queries
from peakflow.errors import Rejected
from peakflow.operations.models import OperationKind, Permit, ReceiptDetails
from peakflow.operations.repository import OperationRepository
from peakflow.operations.service import Operations

KINDS: dict[str, OperationKind] = {
    "login": "login",
    "logout": "logout",
    "activity": "session_activity",
    "registration": "flow_start",
    "recovery": "flow_start",
    "emailChange": "flow_start",
    "registrationAddress": "flow_address_change",
    "resend": "flow_resend",
    "verify": "flow_verify",
    "recoveryComplete": "flow_complete",
    "flowCancel": "flow_cancel",
    "profileUpdate": "profile_update",
    "passwordChange": "password_change",
    "accountDelete": "account_delete",
}
# Идентификатор HTTP-действия задаёт назначение новой заявки.
FLOW_START_PURPOSE: dict[str, FlowPurpose] = {
    "registration": "registration",
    "recovery": "recovery",
    "emailChange": "email_change",
}
PASSWORD_ACTIONS = {"login", "passwordChange", "emailChange", "accountDelete"}
NEW_PASSWORD_ACTIONS = {"registration", "recoveryComplete", "passwordChange"}
EXISTING_FLOW_ACTIONS = {
    "verify",
    "resend",
    "registrationAddress",
    "flowCancel",
    "recoveryComplete",
}
SESSION_RESULT_ACTIONS = {"login", "activity", "recoveryComplete"}
FLOW_RESULT_ACTIONS = FLOW_START_PURPOSE.keys() | (EXISTING_FLOW_ACTIONS - SESSION_RESULT_ACTIONS)
CAPTCHA_ACTIONS = frozenset(
    {"login", "registration", "recovery", "emailChange", "resend", "registrationAddress"}
)
NEW_EMAIL_ACTIONS = frozenset({"registration", "registrationAddress", "emailChange"})
# У verify и resend назначение определяется по собственной заявке браузера.
REGISTRATION_CODE_ACTIONS = frozenset({"verify", "resend"})


@dataclass(frozen=True, repr=False)
class _Call:
    """Входы одного HTTP-действия, включая приватные данные и исходный browser."""

    action: str
    data: dict[str, Any]
    target: str | None
    cookies: dict[str, str]
    csrf: str
    ip: str
    captcha_verified: bool = False


@dataclass(frozen=True, repr=False)
class _Prepared:
    """Канонический адрес и единый парольный результат для финальной транзакции."""

    address: tuple[str, str] | None
    passwords: PreparedPasswords


def _address(action: str, data: dict[str, Any]) -> tuple[str, str] | None:
    """Нормализовать адрес и проверить доставляемость нового адреса до транзакции."""
    if "email" not in data and "new_email" not in data:
        return None
    value = data.get("new_email", data.get("email", ""))
    try:
        address = canonical_email(value)
    except ValueError:
        raise Rejected("email_invalid") from None
    # NFC может превратить некоторые исходные Unicode-символы в ASCII.
    # Проверяем именно ввод, сохраняя прежнюю нормализацию для входа.
    if action in NEW_EMAIL_ACTIONS and not has_ascii_local_part(value.strip()):
        raise Rejected("email_local_part_unsupported")
    return address


def _prepare(
    call: _Call, address: tuple[str, str] | None, reservation: PasswordReservation | None
) -> _Prepared:
    """Выбрать поля сценария и передать только пароли в подготовку без SQL."""
    action, data = call.action, call.data
    current_password = None
    if reservation is not None:
        current_password = data["password"] if action == "login" else data["current_password"]
    new_password = None
    if action in NEW_PASSWORD_ACTIONS:
        new_password = data["password"] if action == "registration" else data["new_password"]
    return _Prepared(address, prepare_passwords(reservation, current_password, new_password))


def _check_browser(ctx: Context, call: _Call) -> None:
    """Потребовать browser, а для мутации также исходный CSRF."""
    ctx.require_browser()
    if call.action in KINDS and not hmac.compare_digest(ctx.csrf(), call.csrf):
        raise Rejected("csrf_failed")


def _status_view(
    action: str, ctx: Context, flows: Flows, resource: UUID | None
) -> dict[str, Any] | None:
    """Собрать свежий статус сессии или заявки для действия с таким контрактом."""
    if action in SESSION_RESULT_ACTIONS:
        return ctx.probe()
    if action in FLOW_RESULT_ACTIONS:
        return flows.state(str(resource))
    return None


class AuthService:
    """
    Владеть engine/часами приложения и транзакциями auth-сценариев.

    Репозитории и контексты создаются на каждый вызов; состояние браузера
    не хранится в сервисе. Argon2 и SmartCaptcha выполняются вне транзакций.
    Успешная реальная проверка учитывается независимо от последующего auth-эффекта.
    """

    def __init__(
        self,
        engine: Engine,
        *,
        clock: Callable[[], datetime] | None = None,
        settings: Settings | None = None,
    ) -> None:
        """
        Сохранить engine/часы и вычислить dummy Argon2 hash без открытия БД.

        Вычисление занимает слот общего semaphore и ту же память, что обычный
        hash. Dummy нужен для проверки пароля отсутствующего аккаунта.
        """
        self.engine = engine
        self.clock = clock
        self.settings = settings or load_settings()
        # Отсутствующий аккаунт проходит Argon2 той же стоимости, без быстрого отказа.
        self.dummy_hash = dummy_hash()

    def handle(
        self,
        action: str,
        data: dict[str, Any],
        target: str | None,
        cookies: dict[str, str],
        csrf: str,
        origin: str | None,
        ip: str,
        now: datetime,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        """
        Выполнить сценарий auth/аккаунта; вернуть результат и изменения cookie.

        Получает момент запроса now; при заданных часах обновляет его после
        дорогой подготовки и ожидания locks. Для парольных действий сначала
        коммитит резерв IP-бюджета, выполняет Argon2 вне транзакций, затем
        повторяет admission и сверяет hash/security_revision в финальной.

        Rejected с persist сохраняет счётчики до выброса; прочие отказы
        откатывают текущую транзакцию. Неизвестный исход commit не повторяется:
        вызывающая сторона должна сверить receipt без перевыпуска cookie.
        """
        if action in KINDS and origin != self.settings.origin:
            raise Rejected("origin_rejected")
        if action == "registrationConfig":
            return {"registration_enabled": self.settings.registration_enabled}, {}
        if not self.settings.registration_enabled and action in {
            "registration",
            "registrationAddress",
        }:
            raise Rejected("registration_closed")
        call = _Call(action, data, target, cookies, csrf, ip)
        address = _address(action, data)
        if action in CAPTCHA_ACTIONS and self.settings.captcha_mode == "smartcaptcha":
            call, replay = self._prepare_captcha(call, now)
            if replay is not None:
                return replay, {}
        reservation = None
        if action in PASSWORD_ACTIONS or action in NEW_PASSWORD_ACTIONS:
            now, reservation, replay = self._admit_preparation(call, address, now)
            if replay is not None:
                return replay, {}
        prepared = _prepare(call, address, reservation)
        return self._finalize(call, prepared, self.clock() if self.clock else now)

    def _prepare_captcha(self, call: _Call, now: datetime) -> tuple[_Call, dict[str, Any] | None]:
        """
        Допустить операцию до сети, затем проверить токен без удержания SQL locks.

        Финальный admission сохраняется. Успешная проверка учитывается отдельным
        commit: последующий неверный пароль не отменяет уже выполненную проверку.
        Replay не обращается к Яндексу и не увеличивает счётчик.
        """
        with Session(self.engine) as session, session.begin():
            ctx, rates = self._lock_context(session, call, now)
            _check_browser(ctx, call)
            flows = Flows(ctx, rates)
            _, receipt = Operations(OperationRepository(session)).admit(
                operation_context(ctx), call.data, KINDS[call.action], call.target
            )
            self._require_registration_for_code(call, flows)
            if receipt:
                return call, self._replay(call.action, ctx, flows, receipt)
            if call.action == "registration":
                require_confirmation(call.data.get("confirmation"))
            if captcha_policy.disabled(ctx.repo, ctx.now):
                return call, None
        verify_captcha(self.settings, call.data.get("captcha", {}).get("token"), call.ip)
        with Session(self.engine) as session, session.begin():
            captcha_policy.record_success(Queries(session))
        return replace(call, captcha_verified=True), None

    def _require_registration_for_code(self, call: _Call, flows: Flows) -> None:
        """Отклонить операции с регистрационным кодом под lock доступной браузеру заявки."""
        if self.settings.registration_enabled or call.action not in REGISTRATION_CODE_ACTIONS:
            return
        assert call.target is not None
        if flows.get(call.target)["purpose"] == "registration":
            raise Rejected("registration_closed")

    def _lock_context(
        self,
        session: Session,
        call: _Call,
        now: datetime,
        *,
        login_key: str | None = None,
        reserved_account: UUID | None = None,
    ) -> tuple[Context, Rates]:
        """
        Взять service lock для удаления, затем субъекты квот, browser и аккаунты.

        Login добавляет кандидата по адресу, финал - аккаунт из reservation.
        Recovery включает владельца до flow locks, чтобы не инвертировать
        account/flow относительно adminDelete. После ожидания обновляет сроки.
        """
        repo = Queries(session)
        if call.action == "accountDelete":
            repo.one(f"SELECT id FROM service_control WHERE id={SERVICE_CONTROL_ID} FOR UPDATE")
        subjects = collect_subjects(repo, call.data, call.target, call.cookies, call.ip)
        rates = Rates(repo, now, subjects)
        related = [value for kind, value in subjects if kind == "account"]
        recovery_address = _address(call.action, call.data) if call.action == "recovery" else None
        owner_key = recovery_address[1] if recovery_address is not None else login_key
        if owner_key is not None:
            # Адресный rate lock уже взят: регистрация или смена email не могут
            # подменить владельца между этим SELECT и Flows.start. Удаление
            # сериализуется account lock; после него start увидит отсутствие owner.
            candidate = repo.one(
                "SELECT id FROM accounts WHERE email_key=:key AND deleted_at IS NULL",
                key=owner_key,
            )
            if candidate:
                related.append(str(candidate["id"]))
        if reserved_account is not None:
            related.append(str(reserved_account))
        ctx = Context(repo, call.cookies, now, related, allow_rebind=call.action == "session")
        ctx.retime(self.clock() if self.clock else now)
        rates.now = ctx.now
        return ctx, rates

    def _admit_preparation(
        self, call: _Call, address: tuple[str, str] | None, now: datetime
    ) -> tuple[datetime, PasswordReservation | None, dict[str, Any] | None]:
        """
        Проверить replay и капчу, при необходимости закоммитить резерв попытки.

        Резерв возвращается после commit, чтобы Argon2 выполнялся вне транзакции.
        Replay возвращает свежий статус без нового расхода бюджета или cookie.
        """
        action = call.action
        login_key = None
        if action == "login":
            assert address is not None
            _, login_key = address
        with Session(self.engine) as session, session.begin():
            ctx, rates = self._lock_context(session, call, now, login_key=login_key)
            _check_browser(ctx, call)
            _, receipt = Operations(OperationRepository(session)).admit(
                operation_context(ctx), call.data, KINDS[action], call.target
            )
            if receipt:
                return ctx.now, None, self._replay(action, ctx, Flows(ctx, rates), receipt)
            if action == "registration":
                require_confirmation(call.data.get("confirmation"))
            if action in {"login", "registration"}:
                captcha_policy.require_captcha(
                    self.settings,
                    ctx.repo,
                    ctx.now,
                    call.data.get("captcha", {}).get("token"),
                    verified=call.captcha_verified,
                )
            reservation = (
                reserve_password(ctx, rates, login_key, self.dummy_hash)
                if action in PASSWORD_ACTIONS
                else None
            )
            return ctx.now, reservation, None

    def _finalize(
        self, call: _Call, prepared: _Prepared, now: datetime
    ) -> tuple[dict[str, Any], dict[str, str]]:
        """
        Повторить допуск и зафиксировать эффект вместе с receipt.

        Исключение с persist покидает метод после commit счётчиков. Неизвестный
        исход commit передаётся вызывающему без внутреннего повтора.
        """
        action, target = call.action, call.target
        reservation = prepared.passwords.reservation
        failure = None
        with Session(self.engine) as session, session.begin():
            ctx, rates = self._lock_context(
                session, call, now, reserved_account=reservation.account_id if reservation else None
            )
            flows = Flows(ctx, rates)
            if action == "session":
                return ctx.probe(), ctx.cookies
            _check_browser(ctx, call)
            if action == "captchaConfig":
                return captcha_policy.public_config(self.settings, ctx.repo, ctx.now), {}
            if action == "account":
                return ctx.profile(), {}
            if action == "flow":
                assert target is not None
                return flows.state(target), {}
            operations = Operations(OperationRepository(session))
            permit, receipt = operations.admit(
                operation_context(ctx), call.data, KINDS[action], target
            )
            # Общие verify/resend обслуживают и восстановление. Сверяем назначение
            # перед эффектом и возвратом receipt, даже с ранее выданным permit.
            self._require_registration_for_code(call, flows)
            if receipt:
                return self._replay(action, ctx, flows, receipt), {}
            try:
                result = self._apply(call, prepared, flows, operations, permit)
            except Rejected as error:
                if not error.persist:
                    raise
                # Исключение внутри with откатило бы запись потраченной попытки.
                failure = error
                result = {}
        if failure:
            raise failure
        return result, ctx.cookies

    def _apply(
        self,
        call: _Call,
        prepared: _Prepared,
        flows: Flows,
        operations: Operations,
        permit: Permit,
    ) -> dict[str, Any]:
        """Выполнить допущенную мутацию и записать receipt в текущей транзакции."""
        ctx = flows.ctx
        resource = self._execute(call, prepared, flows)
        revision = None
        if call.action == "profileUpdate" and resource is not None:
            row = ctx.repo.one("SELECT profile_revision FROM accounts WHERE id=:id", id=resource)
            revision = row["profile_revision"] if row else None
        # Вход или смена безопасности могли заменить владельца и сессию.
        result = operations.receipt(
            operation_context(ctx), permit, ReceiptDetails(resource, revision)
        )
        view = _status_view(call.action, ctx, flows, resource)
        return result if view is None else view

    def _replay(
        self, action: str, ctx: Context, flows: Flows, receipt: RowMapping
    ) -> dict[str, Any]:
        """Прочитать текущий статус по допущенному receipt без выдачи cookie."""
        view = _status_view(action, ctx, flows, receipt["resource_id"])
        if view is not None:
            return view
        return Operations(OperationRepository(ctx.repo.session)).result(
            operation_context(ctx), str(receipt["operation_id"])
        )

    def _execute(self, call: _Call, prepared: _Prepared, flows: Flows) -> UUID | None:
        """Сверить пароль под locks и направить мутацию в её предметный сценарий."""
        action, ctx = call.action, flows.ctx
        reservation = prepared.passwords.reservation
        if action in PASSWORD_ACTIONS:
            assert reservation is not None
            recheck_password(flows.rates, reservation, prepared.passwords.matched)
            if action == "login":
                ctx.new_session(reservation.account_id, explicit_login=True)
                owner: UUID | None = ctx.account["id"] if ctx.account else None
                return owner
        if action in FLOW_START_PURPOSE:
            return self._start_flow(call, prepared, flows)
        if action in EXISTING_FLOW_ACTIONS:
            return self._execute_flow(call, prepared, flows)
        return self._execute_account(call, prepared.passwords.new_hash, ctx, flows)

    def _start_flow(self, call: _Call, prepared: _Prepared, flows: Flows) -> UUID:
        """Применить политику капчи перед предметными условиями старта."""
        ctx = flows.ctx
        captcha_policy.require_captcha(
            self.settings,
            ctx.repo,
            ctx.now,
            call.data.get("captcha", {}).get("token"),
            verified=call.captcha_verified,
        )
        assert prepared.address is not None
        return flow_actions.start_flow(
            flows,
            FLOW_START_PURPOSE[call.action],
            call.data["tab_id"],
            call.data.get("name"),
            prepared.address,
            prepared.passwords.new_hash,
        )

    def _execute_flow(self, call: _Call, prepared: _Prepared, flows: Flows) -> UUID:
        """Применить действие к заблокированной заявке и вернуть её ID для receipt."""
        ctx, target = flows.ctx, call.target
        assert target is not None
        flow = flows.get(target, True)
        if call.action == "verify":
            flows.verify(flow, call.data)
        elif call.action == "flowCancel":
            flows.finish(flow, "cancelled")
        elif call.action == "resend":
            captcha_policy.require_captcha(
                self.settings,
                ctx.repo,
                ctx.now,
                call.data.get("captcha", {}).get("token"),
                verified=call.captcha_verified,
            )
            flow_actions.resend_code(flows, flow, call.data["recipient"])
        elif call.action == "registrationAddress":
            captcha_policy.require_captcha(
                self.settings,
                ctx.repo,
                ctx.now,
                call.data.get("captcha", {}).get("token"),
                verified=call.captcha_verified,
            )
            assert prepared.address is not None
            flow_actions.change_registration_address(flows, flow, prepared.address)
        else:
            assert prepared.passwords.new_hash is not None
            flow_actions.complete_recovery(flows, flow, prepared.passwords.new_hash)
        identity: UUID = flow["id"]
        return identity

    @staticmethod
    def _execute_account(call: _Call, new_hash: str | None, ctx: Context, flows: Flows) -> UUID:
        """Изменить текущий аккаунт или сессию в транзакции уже допущенной мутации."""
        action, data, repo, now = call.action, call.data, ctx.repo, ctx.now
        ctx.require_account()
        assert ctx.account is not None and ctx.session is not None
        owner: UUID = ctx.account["id"]
        if action == "logout":
            repo.execute(
                "UPDATE sessions SET revoked_at=:now WHERE id=:id",
                now=now,
                id=ctx.session["id"],
            )
            ctx.cookies["session"] = ""
        elif action == "activity":
            repo.execute(
                "UPDATE sessions SET last_activity_at=:now WHERE id=:id",
                now=now,
                id=ctx.session["id"],
            )
        elif action == "profileUpdate":
            if data["expected_revision"] != ctx.account["profile_revision"]:
                raise Rejected("profile_revision_conflict")
            repo.execute(
                "UPDATE accounts SET name=:name,profile_revision=profile_revision+1 WHERE id=:id",
                name=data["name"],
                id=owner,
            )
        elif action == "accountDelete":
            delete(repo, owner, now)
            ctx.cookies["session"] = ""
        elif action == "passwordChange":
            repo.execute(
                "UPDATE accounts SET password_hash=:hash WHERE id=:id",
                hash=new_hash,
                id=owner,
            )
            flows.security_change(owner)
            enqueue(repo, now, ctx.account["email"], owner, template="password_changed")
        return owner
