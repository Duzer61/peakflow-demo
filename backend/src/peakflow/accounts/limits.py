"""Общие ограничения профиля и будущих форм авторизации."""

from datetime import date

NAME_MAX = 100
PASSWORD_MIN = 12
PASSWORD_MAX = 64
SHORT_PASSWORD_MAX = 15
SHORT_PASSWORD_MIN_DISTINCT = 5
BIRTH_MIN_DATE = date(1900, 1, 1)
