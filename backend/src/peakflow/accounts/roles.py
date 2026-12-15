"""Роль аккаунта и привязка административного доступа к явному входу."""

from typing import Literal

type AccountRole = Literal["user", "admin", "owner"]
type AdminRole = Literal["admin", "owner"]


def active_role(
    role: AccountRole, role_revision: int, session_revision: int | None
) -> AdminRole | None:
    """Дать доступ только сессии, получившей именно действующее назначение."""
    if role != "user" and role_revision == session_revision:
        return role
    return None
