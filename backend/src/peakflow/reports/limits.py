"""Квоты, сроки и ограничения жизненного цикла PDF."""

from datetime import timedelta
from typing import Literal

# Бюджет нормализованных комментариев во всём снимке.
REPORT_COMMENT_CODEPOINTS_MAX = 100_000

REPORT_HOURLY_LIMIT = 3
REPORT_DAILY_LIMIT = 6


# Окна отсчитываются от принятия. Очистка сохраняет записи для обоих окон.
REPORT_HOURLY_WINDOW = timedelta(hours=1)
REPORT_DAILY_WINDOW = timedelta(hours=24)
REPORT_QUOTA_WINDOWS = (
    (REPORT_HOURLY_WINDOW, REPORT_HOURLY_LIMIT),
    (REPORT_DAILY_WINDOW, REPORT_DAILY_LIMIT),
)
REPORT_QUOTA_RETENTION = max(window for window, _ in REPORT_QUOTA_WINDOWS)

ReportState = Literal["queued", "preparing", "rendering", "ready", "failed", "cancelled", "expired"]
# Эти состояния допускают переход исхода текущей попытки.
RENDERING_REPORT_STATES: tuple[ReportState, ...] = ("preparing", "rendering")
# Снимок и параметры нужны всё время, пока job может выполняться.
ACTIVE_REPORT_STATES: tuple[ReportState, ...] = ("queued", *RENDERING_REPORT_STATES)
# Предел очереди общий для сервиса, подсказка клиенту задаётся независимо.
REPORT_QUEUE_CAPACITY = 10
REPORT_CAPACITY_RETRY_SECONDS = 10
# Первый старт и окончательная остановка отсчитываются от принятия задания.
REPORT_FIRST_START_TTL = timedelta(minutes=10)
REPORT_JOB_TTL = timedelta(minutes=20)
# Файл доступен после публикации, карточка живёт дольше для сверки результата.
REPORT_FILE_TTL = timedelta(hours=1)
REPORT_CARD_TTL = timedelta(hours=2)

# Повтор допускается только после доказанной остановки, если успеет начаться.
REPORT_MAX_ATTEMPTS = 2
REPORT_RETRY_DELAY = timedelta(seconds=10)
# Таймер процесса учитывает остаток срока задания. Hard limit страхует зависший child.
REPORT_SOFT_LIMIT_SECONDS = 120
REPORT_HARD_LIMIT_SECONDS = 180
# Брокер даёт child завершиться по hard limit до повторной доставки.
REPORT_BROKER_VISIBILITY_SECONDS = 240
# Частая проверка отзыва независима от записи heartbeat. Устаревший heartbeat
# отмечает подозрение, а право нового рендера всё равно даёт только flock.
REPORT_OWNER_POLL_SECONDS = 1
REPORT_HEARTBEAT_SECONDS = 10
REPORT_HEARTBEAT_STALE = timedelta(seconds=30)

# Слоты считают физически незавершённые передачи, включая оборванные до сверки.
TRANSFER_SERVICE_LIMIT = 10
TRANSFER_ACCOUNT_LIMIT = 2
TRANSFER_LIMIT_RETRY_SECONDS = 5
# Один общий бюджет применяется в ASGI-таймере и в записи передачи.
TRANSFER_TTL = timedelta(minutes=10)
