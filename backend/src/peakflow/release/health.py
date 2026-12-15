"""Контроль свежести рабочего цикла без Redis-очереди и пользовательских данных."""

import time
from pathlib import Path

# Метка живёт в слое процесса и не наследуется при пересоздании контейнера.
HEARTBEAT = Path("/app/.local/maintenance.health")
# Оба цикла опрашивают PG каждые пять секунд. Допускаем краткую задержку I/O.
HEARTBEAT_MAX_AGE_SECONDS = 30


def maintenance_completed() -> None:
    """Подтвердить успешный проход очистки и диспетчеризации."""
    HEARTBEAT.touch()


def maintenance_ready() -> bool:
    """Отклонить отсутствующую или устаревшую метку успешной итерации."""
    try:
        return time.time() - HEARTBEAT.stat().st_mtime < HEARTBEAT_MAX_AGE_SECONDS
    except OSError:
        return False
