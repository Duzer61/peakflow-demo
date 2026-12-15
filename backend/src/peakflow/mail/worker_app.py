"""Точка запуска рабочего SMTP worker с проверкой файлов до старта Celery."""

import os
import sys

from peakflow.config import load_settings
from peakflow.runtime_files import PUBLIC_RUNTIME
from peakflow.security.encryption import mail_payload_key


def main() -> None:
    """Проверить ключи и передать исходную команду Celery с тем же PID."""
    settings = load_settings()
    if settings.runtime != PUBLIC_RUNTIME or settings.smtp_mode == "mailpit":
        raise ValueError("Public mail worker requires public runtime and external SMTP")
    mail_payload_key()
    command = sys.argv[1:]
    if not command:
        raise ValueError("Missing mail worker command")
    os.execv(command[0], command)


if __name__ == "__main__":
    main()
