"""Закрытый локальный том и физические блокировки процессов на одном хосте."""

import fcntl
import os
from pathlib import Path
from types import TracebackType
from typing import BinaryIO
from uuid import UUID

# Только эти суффиксы принадлежат временному и готовому артефакту.
PART_SUFFIX = ".part"
PDF_SUFFIX = ".pdf"


class PhysicalLock:
    """Держать flock до закрытия fd/смерти процесса; lock-файлы никогда не удаляются."""

    def __init__(self, path: Path) -> None:
        """Открыть стабильный inode без следования symlink; захват неблокирующий."""
        self.fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            os.close(self.fd)
            raise

    def __enter__(self) -> PhysicalLock:
        """Передать уже захваченную блокировку вызывающему контексту."""
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Освободить inode только после завершения защищённого физического эффекта."""
        os.close(self.fd)


class Storage:
    """Имена файлов только из UUID; каталог вне HTTP-раздачи, без пользовательского имени."""

    def __init__(self, root: Path) -> None:
        """Создать private-каталог; всё содержимое принадлежит только роли PDF."""
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.root = root.resolve()

    def lock(self) -> PhysicalLock:
        """Подтвердить единственность физического renderer на общем локальном томе."""
        return PhysicalLock(self.root / "renderer.lock")

    def transfer_lock(self, slot: int) -> PhysicalLock:
        """Открыть один и тот же inode при начале передачи и при сверке остановки."""
        return PhysicalLock(self.root / f"transfer-{slot}.lock")

    def path(self, job: UUID, key: UUID, partial: bool = False) -> Path:
        """Не принимать произвольные относительные/абсолютные пути из HTTP/БД."""
        suffix = PART_SUFFIX if partial else PDF_SUFFIX
        return self.root / f"{job}.{key}{suffix}"

    def open(self, job: UUID, key: UUID) -> BinaryIO:
        """Закрепить подтверждённый inode до снятия service lock/последующей очистки."""
        fd = os.open(self.path(job, key), os.O_RDONLY | os.O_NOFOLLOW)
        return os.fdopen(fd, "rb")
