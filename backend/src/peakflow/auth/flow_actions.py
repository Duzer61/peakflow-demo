"""Прикладные действия с живой auth-заявкой в транзакции координатора."""

from uuid import UUID

from sqlalchemy import RowMapping

from peakflow.auth.flows import Flows
from peakflow.auth.limits import CodeRecipient, FlowPurpose
from peakflow.auth.mail import enqueue
from peakflow.errors import Rejected


def start_flow(
    flows: Flows,
    purpose: FlowPurpose,
    tab_id: str,
    name: str | None,
    address: tuple[str, str],
    pending_hash: str | None,
) -> UUID:
    """
    Проверить адрес и создать flow/кодовые письма в текущей транзакции.

    Browser/CSRF/permit/captcha и пароль уже проверены координатором, адрес
    канонизирован. Получает только поля вкладки/имени, без HTTP-payload.
    Recovery-owner уже включён в account locks до входа в автомат Flows.
    """
    ctx = flows.ctx
    email, key = address
    if purpose == "email_change":
        ctx.require_account()
        assert ctx.account is not None
        if key == ctx.account["email_key"]:
            raise Rejected("validation_failed")
        # Ранний отказ не резервирует адрес. Оба кода по-прежнему завершаются
        # конкурентной сверкой занятости в Flows._confirm_email_change.
        if ctx.repo.one(
            "SELECT id FROM accounts WHERE email_key=:key AND deleted_at IS NULL AND id<>:id",
            key=key,
            id=ctx.account["id"],
        ):
            raise Rejected("email_unavailable")
    return flows.start(purpose, {"tab_id": tab_id, "name": name}, email, key, pending_hash)


def resend_code(flows: Flows, flow: RowMapping, recipient: CodeRecipient) -> None:
    """Выдать код неподтверждённой стороне живого flow с прежними бюджетами/сроками."""
    allowed = ("old", "new") if flow["purpose"] == "email_change" else ("primary",)
    if recipient not in allowed or flow["state"] != "code":
        raise Rejected("flow_state_changed")
    if (flow["old_confirmed_at"] and recipient == "old") or (
        flow["new_confirmed_at"] and recipient == "new"
    ):
        raise Rejected("flow_state_changed")
    flows.issue(flow, recipient)


def change_registration_address(flows: Flows, flow: RowMapping, address: tuple[str, str]) -> None:
    """
    Заменить адрес живой регистрации и код после исходного cooldown.

    Pending hash/name, tab и deadline не меняются. Отказ адресного бюджета
    откатывает и смену адреса, и все изменения кода/mail в транзакции координатора.
    """
    repo, now, target = flows.repo, flows.now, str(flow["id"])
    if flow["purpose"] != "registration" or flow["state"] != "code":
        raise Rejected("flow_state_changed")
    # Cooldown берётся из исходной заявки, а не начинается заново для нового адреса.
    old = repo.one("SELECT * FROM auth_codes WHERE flow_id=:id", id=target)
    if old and old["resend_at"] > now:
        raise Rejected("rate_limited", max(1, int((old["resend_at"] - now).total_seconds())))
    email, key = address
    repo.execute(
        "UPDATE auth_flows SET email=:email,email_key=:key WHERE id=:id",
        email=email,
        key=key,
        id=target,
    )
    flows.issue(flows.get(target, True), "primary")


def complete_recovery(flows: Flows, flow: RowMapping, new_hash: str) -> None:
    """
    Применить hash по живому grant, отозвать доступ и поставить notice атомарно.

    Вызывается после нового admission и получения live flow. Повторно проверяет
    срок grant, активность owner и security_revision; commit/receipt у координатора.
    """
    repo, now, target = flows.repo, flows.now, str(flow["id"])
    if (
        flow["state"] != "new_password"
        or not flow["grant_hash"]
        or (flow["grant_expires_at"] <= now)
    ):
        raise Rejected("grant_expired")
    owner = repo.one("SELECT * FROM accounts WHERE id=:id FOR UPDATE", id=flow["account_id"])
    if not owner or owner["deleted_at"] or owner["security_revision"] != flow["security_revision"]:
        raise Rejected("flow_expired")
    repo.execute(
        "UPDATE accounts SET password_hash=:hash WHERE id=:id",
        hash=new_hash,
        id=owner["id"],
    )
    flows.security_change(owner["id"], target)
    enqueue(repo, now, owner["email"], owner["id"], template="password_reset")
