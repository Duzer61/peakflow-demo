"""Парольная попытка: SQL-резерв, дорогая подготовка и сверка в транзакции сценария."""

from dataclasses import dataclass
from uuid import UUID

from peakflow.auth.context import Context
from peakflow.auth.passwords import PasswordDistinctCharactersError, password_hash, password_matches
from peakflow.auth.rates import Rates
from peakflow.errors import Rejected

# Заведомо синтетическая фраза для равной стоимости отсутствующего аккаунта.
DUMMY_PASSWORD = "Synthetic dummy credential phrase 2026"


@dataclass(frozen=True, repr=False)
class PasswordReservation:
    """Снимок credentials после резерва IP-бюджета, без Session/ORM-состояния."""

    account_id: UUID | None
    address_key: str
    encoded: str
    security_revision: int | None


@dataclass(frozen=True, repr=False)
class PreparedPasswords:
    """Результаты Argon2 одного запроса; сами по себе прав на действие не дают."""

    reservation: PasswordReservation | None
    matched: bool
    new_hash: str | None


def dummy_hash() -> str:
    """Вычислить dummy под общим Argon2 semaphore; вызывается при создании сервиса."""
    return password_hash(DUMMY_PASSWORD)


def reserve_password(
    ctx: Context, rates: Rates, login_key: str | None, dummy: str
) -> PasswordReservation:
    """
    Зарезервировать IP-бюджет после общих locks в транзакции координатора.

    Неизвестный login сохраняет dummy credentials для настоящего verify.
    Резерв можно применять только после успешного commit этой фазы.
    """
    if login_key is not None:
        account = ctx.repo.one(
            "SELECT * FROM accounts WHERE email_key=:key AND deleted_at IS NULL FOR UPDATE",
            key=login_key,
        )
        key = login_key
    else:
        ctx.require_account()
        account = ctx.account
        assert account is not None
        key = account["email_key"]
    rates.for_address(key).password_budget()
    return PasswordReservation(
        account["id"] if account else None,
        key,
        account["password_hash"] if account else dummy,
        account["security_revision"] if account else None,
    )


def prepare_passwords(
    reservation: PasswordReservation | None,
    current_password: str | None,
    new_password: str | None,
) -> PreparedPasswords:
    """
    Выполнить verify/hash вне SQL-транзакций, включая ожидание HASH_SLOTS.

    None отключает соответствующую фазу. Результат требует нового admission
    и recheck: смена credentials между фазами отменяет прежний успех.
    """
    matched = False
    if reservation is not None:
        assert current_password is not None
        matched = password_matches(reservation.encoded, current_password)
    new_hash = None
    if new_password is not None:
        try:
            new_hash = password_hash(new_password)
        except PasswordDistinctCharactersError:
            raise Rejected("password_distinct_characters") from None
        except ValueError:
            raise Rejected("password_rejected") from None
    return PreparedPasswords(reservation, matched, new_hash)


def recheck_password(rates: Rates, reservation: PasswordReservation, matched: bool) -> None:
    """
    Сверить активность/hash/revision и записать парольный результат в текущей F.

    Штраф относится к исходному адресу. Отказ persist требует commit у координатора;
    IP-бюджет уже сохранён отдельной P, независимо от исхода этой транзакции.
    """
    account = rates.repo.one(
        "SELECT * FROM accounts WHERE id=:id AND deleted_at IS NULL FOR UPDATE",
        id=reservation.account_id,
    )
    # Успешный Argon2 не даёт права после удаления или замены credentials.
    matches = bool(
        matched
        and account
        and account["password_hash"] == reservation.encoded
        and account["security_revision"] == reservation.security_revision
    )
    rates.for_address(reservation.address_key).password_result(matches)
    if not matches:
        raise Rejected("credentials_invalid", persist=True)
