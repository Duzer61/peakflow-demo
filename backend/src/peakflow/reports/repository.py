"""Общие короткие переходы PDF в Session вызывающего сценария без commit."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import RowMapping

from peakflow.db.queries import SERVICE_CONTROL_ID, Queries
from peakflow.reports.limits import (
    RENDERING_REPORT_STATES,
    REPORT_CARD_TTL,
    REPORT_MAX_ATTEMPTS,
    REPORT_RETRY_DELAY,
)


def locked_control(q: Queries) -> RowMapping | None:
    """Взять SQL-блокировку координатора до аккаунта и задания."""
    return q.one(f"SELECT * FROM service_control WHERE id={SERVICE_CONTROL_ID} FOR UPDATE")


def owns_renderer(control: RowMapping | None, job: UUID, generation: int) -> bool:
    """Сопоставить ID и поколение в PostgreSQL; физическое владение подтверждает flock."""
    return (
        control is not None
        and control["renderer_id"] == job
        and control["render_generation"] == generation
    )


def mark_renderer_stopped(q: Queries, now: datetime) -> None:
    """Освободить SQL-слот под service lock после подтверждённой физической остановки."""
    q.execute(
        "UPDATE service_control SET renderer_id=NULL,renderer_state='stopped',"
        f"stopped_at=:now WHERE id={SERVICE_CONTROL_ID}",
        now=now,
    )


def cancel(q: Queries, job: UUID, now: datetime) -> None:
    """Закрыть задание удалённого владельца, сохранив срок карточки и физический слот."""
    q.execute(
        "UPDATE report_jobs SET state='cancelled',terminal_at=:now,"
        "cleanup_at=:cleanup WHERE id=:id",
        id=job,
        now=now,
        cleanup=now + REPORT_CARD_TTL,
    )


def finish(q: Queries, job: UUID, now: datetime, code: str) -> None:
    """Зафиксировать отказ без освобождения физического слота; commit принадлежит сценарию."""
    q.execute(
        "UPDATE report_jobs SET state='failed',error_code=:code,terminal_at=:now,"
        "cleanup_at=:cleanup WHERE id=:id",
        id=job,
        code=code,
        now=now,
        cleanup=now + REPORT_CARD_TTL,
    )
    q.execute("UPDATE report_snapshots SET cleanup_at=:now WHERE job_id=:id", id=job, now=now)


def retry_or_finish(
    q: Queries, job: RowMapping, now: datetime, code: str, *, retryable: bool
) -> None:
    """
    Зафиксировать исход под lock задания с прежним бюджетом и deadline.

    Вызывающий уже подтвердил завершение физической работы и передаёт признак
    допустимой причины повтора. SQL-слот остаётся в ведении вызывающего.
    """
    next_attempt = now + REPORT_RETRY_DELAY
    if retryable and job["attempt"] < REPORT_MAX_ATTEMPTS and next_attempt < job["deadline_at"]:
        q.execute(
            "UPDATE report_jobs SET state='queued',next_attempt_at=:next WHERE id=:id",
            id=job["id"],
            next=next_attempt,
        )
    else:
        finish(q, job["id"], now, code)


def recover_renderer(q: Queries, control: RowMapping, now: datetime) -> None:
    """
    Восстановить покинутую попытку под service lock после захвата flock.

    Надзор помечает известный hard-timeout как stopping. Только владение
    flock доказывает stop, а причина определяет возможность повтора.
    Переход и освобождение SQL-слота входят в транзакцию вызывающего.
    """
    previous = control["renderer_id"]
    if previous is None:
        return
    job = q.one("SELECT * FROM report_jobs WHERE id=:id FOR UPDATE", id=previous)
    if job and job["state"] in RENDERING_REPORT_STATES:
        retry_or_finish(
            q, job, now, "report_timeout", retryable=control["renderer_state"] == "stopping"
        )
    mark_renderer_stopped(q, now)
