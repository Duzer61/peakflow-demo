"""Родитель prefork отмечает причину остановки; право нового render даёт только flock."""

from typing import Any
from uuid import UUID

from celery import Task  # type: ignore[import-untyped]
from celery.worker.request import Request  # type: ignore[import-untyped]
from sqlalchemy import create_engine, text

from peakflow.config import POSTGRES_BOUNDED_OPTIONS, load_settings
from peakflow.db.queries import SERVICE_CONTROL_ID


class PDFRequest(Request):  # type: ignore[misc]
    """Не считать soft-timeout/heartbeat подтверждением завершения child."""

    def on_timeout(self, soft: bool, timeout: float) -> None:
        """Разрешить ограниченный повтор hard-timeout только ПОСЛЕ освобождения flock."""
        if not soft:
            engine = create_engine(
                load_settings().database_url,
                hide_parameters=True,
                connect_args={"options": POSTGRES_BOUNDED_OPTIONS},
            )
            try:
                job = UUID(self.args[0])
                with engine.begin() as db:
                    db.execute(
                        text(
                            "UPDATE service_control SET renderer_state='stopping' "
                            f"WHERE id={SERVICE_CONTROL_ID} AND renderer_id=:id"
                        ),
                        {"id": job},
                    )
            except Exception:
                # Неизвестная причина смерти (включая OOM/SIGKILL) не получает
                # автоматический retry: лучше известный final failure без второй OOM.
                pass
            finally:
                engine.dispose()
        super().on_timeout(soft, timeout)


class PDFTask(Task):  # type: ignore[misc]
    """Использовать родительский Request для hard limit без приватных аргументов в логах."""

    Request = "peakflow.reports.supervision:PDFRequest"

    def on_failure(
        self,
        exc: BaseException,
        task_id: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        einfo: Any,
    ) -> None:
        """Не выводить произвольные исключения/аргументы; PG остаётся источником статуса."""
