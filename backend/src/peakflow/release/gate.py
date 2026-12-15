"""Физический барьер HTTP и SMTP в одном Linux-контуре."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from fcntl import LOCK_EX, LOCK_NB, LOCK_SH, flock
from pathlib import Path


@dataclass(frozen=True)
class Gate:
    """Стабильный inode блокировки и отдельный маркер разрешённого приёма."""

    lock: str
    marker: str


HTTP_GATE = Gate("http.lock", "http.open")
MAIL_GATE = Gate("mail.lock", "mail.open")


@contextmanager
def admit(directory: Path, gate: Gate) -> Iterator[bool]:
    """Держать shared lock до конца запроса/попытки, включая тело PDF."""
    # Сначала lock, потом маркер. Иначе оператор мог бы увидеть пустой барьер
    # между чтением разрешения и фактическим началом работы.
    fd = None
    accepted = False
    try:
        fd = os.open(directory / gate.lock, os.O_RDONLY | os.O_NOFOLLOW)
        flock(fd, LOCK_SH | LOCK_NB)
        accepted = (directory / gate.marker).is_file()
    except OSError:
        pass
    try:
        yield accepted
    finally:
        if fd is not None:
            os.close(fd)


def drained(directory: Path, gate: Gate) -> bool:
    """Подтвердить отсутствие исполнителей за закрытым барьером."""
    try:
        with (directory / gate.lock).open("rb") as lock:
            flock(lock, LOCK_EX | LOCK_NB)
            return not (directory / gate.marker).exists()
    except OSError:
        return False
