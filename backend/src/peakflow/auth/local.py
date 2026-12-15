"""Операторские действия только над закрытым локальным синтетическим контуром."""

import argparse
from datetime import UTC, datetime, timedelta
from time import sleep

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from peakflow.auth.flows import finish_flow
from peakflow.auth.limits import (
    ACTIVE_FLOW_STEPS,
    OTP_MAX_FAILURES,
    RATE_EVENT_TTL,
    SESSION_IDLE_TTL,
)
from peakflow.config import load_settings
from peakflow.db.queries import SERVICE_CONTROL_ID, Queries
from peakflow.mail.limits import MAIL_CARD_TTL
from peakflow.mail.transport import send
from peakflow.mail.worker import Worker

# Ручное отключение капчи ограничено одними сутками. По умолчанию действует час.
CAPTCHA_DISABLE_MIN_MINUTES = 1
CAPTCHA_DISABLE_MAX_MINUTES = int(timedelta(days=1).total_seconds() / 60)
CAPTCHA_DISABLE_DEFAULT_MINUTES = 60


def cleanup(engine: Engine, now: datetime) -> None:
    """
    Удалить истёкшие auth-данные одной собственной транзакцией.

    Логическое истечение уже проверяется запросами, независимо от этой уборки.
    Активные flow выбираются SKIP LOCKED; занятые дождутся следующего прохода.
    Browser с ещё живой сессией сохраняется для последующей перепривязки.
    Это локальная уборка, не полный maintenance/надзор production.
    """
    with Session(engine) as session, session.begin():
        repo = Queries(session)
        # Начало выдачи тоже берёт service lock: проверка отсутствия передачи
        # и удаление её сессии не должны расходиться по разным снимкам.
        repo.one(f"SELECT id FROM service_control WHERE id={SERVICE_CONTROL_ID} FOR UPDATE")
        repo.execute(
            "UPDATE auth_codes SET verifier=:empty WHERE expires_at<=:now "
            "OR consumed_at IS NOT NULL OR failures>=:max_failures",
            max_failures=OTP_MAX_FAILURES,
            empty=b"",
            now=now,
        )
        for expired_flow in repo.rows(
            "SELECT * FROM auth_flows WHERE state = ANY(:steps) AND expires_at<=:now "
            "FOR UPDATE SKIP LOCKED",
            steps=list(ACTIVE_FLOW_STEPS),
            now=now,
        ):
            finish_flow(repo, now, expired_flow, "expired")
        repo.execute("DELETE FROM auth_flows WHERE status_until<=:now", now=now)
        repo.execute("DELETE FROM operation_receipts WHERE cleanup_at<=:now", now=now)
        repo.execute(
            "DELETE FROM sessions s WHERE (absolute_expires_at<=:now "
            "OR last_activity_at<=:idle OR revoked_at IS NOT NULL) "
            "AND NOT EXISTS (SELECT 1 FROM report_transfers t "
            "WHERE t.session_id=s.id AND t.stopped_at IS NULL)",
            now=now,
            idle=now - SESSION_IDLE_TTL,
        )
        # Даже истёкшая/отозванная сессия нужна до физического stop передачи:
        # CASCADE не должен стирать её контрольную запись раньше PDF-maintenance.
        # CASCADE старого browser иначе удалил бы ещё живой поздний полноценный вход.
        repo.execute(
            "DELETE FROM browser_contexts b WHERE expires_at<=:now AND NOT EXISTS "
            "(SELECT 1 FROM sessions s WHERE s.browser_id=b.id AND s.revoked_at IS NULL "
            "AND s.absolute_expires_at>:now AND s.last_activity_at>:idle) "
            "AND NOT EXISTS (SELECT 1 FROM sessions s JOIN report_transfers t "
            "ON t.session_id=s.id WHERE s.browser_id=b.id AND t.stopped_at IS NULL)",
            now=now,
            idle=now - SESSION_IDLE_TTL,
        )
        repo.execute(
            "DELETE FROM rate_events WHERE occurred_at<=:then",
            then=now - RATE_EVENT_TTL,
        )
        repo.execute(
            "DELETE FROM rate_subjects WHERE expires_at<=:now "
            "AND NOT EXISTS (SELECT 1 FROM rate_events e "
            "WHERE e.subject_hash=rate_subjects.subject_hash)",
            now=now,
        )
        repo.execute(
            "DELETE FROM mail_payloads WHERE job_id IN "
            "(SELECT id FROM mail_jobs WHERE send_until<=:now)",
            now=now,
        )
        repo.execute(
            "UPDATE mail_jobs SET state='expired',terminal_at=:now,"
            "cleanup_at=:cleanup WHERE state='queued' AND send_until<=:now",
            now=now,
            cleanup=now + MAIL_CARD_TTL,
        )
        repo.execute("DELETE FROM mail_jobs WHERE cleanup_at<=:now", now=now)


def main() -> None:
    """
    Выполнить локальную команду или цикл над синтетическим контуром.

    Настройки фиксирует load_settings без dotenv/внешних DSN. Каждая уборка,
    смена капчи и claim/terminal почты имеют собственные транзакции; SMTP
    выполняется после claim commit, без locks. Не реализует полный протокол
    почтового worker: сбой/unknown не разрешает автоматическую новую попытку.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("captcha-disable", "captcha-enable", "status", "mail", "cleanup")
    )
    parser.add_argument("--minutes", type=int, default=CAPTCHA_DISABLE_DEFAULT_MINUTES)
    parser.add_argument("--watch", action="store_true")
    args = parser.parse_args()
    if not CAPTCHA_DISABLE_MIN_MINUTES <= args.minutes <= CAPTCHA_DISABLE_MAX_MINUTES:
        parser.error(
            f"minutes must be between {CAPTCHA_DISABLE_MIN_MINUTES} "
            f"and {CAPTCHA_DISABLE_MAX_MINUTES}"
        )
    settings = load_settings()
    engine = create_engine(settings.database_url, hide_parameters=True)
    while True:
        now = datetime.now(UTC)
        if args.action in {"captcha-disable", "captcha-enable", "status"}:
            with engine.begin() as db:
                if args.action != "status":
                    db.exec_driver_sql(
                        "UPDATE service_control SET captcha_disabled_until=%s "
                        f"WHERE id={SERVICE_CONTROL_ID}",
                        (
                            now + timedelta(minutes=args.minutes)
                            if args.action == "captcha-disable"
                            else None,
                        ),
                    )
                until = db.exec_driver_sql(
                    "SELECT captcha_disabled_until FROM service_control "
                    f"WHERE id={SERVICE_CONTROL_ID}"
                ).scalar()
                print(
                    "captcha disabled until " + until.isoformat()
                    if until and until > now
                    else "captcha required"
                )
        elif args.action == "cleanup":
            cleanup(engine, now)
            print("local cleanup complete")
        else:
            # Совместимость прежней локальной команды с единым sender-протоколом.
            with Session(engine) as session:
                row = Queries(session).one(
                    "SELECT j.id FROM mail_jobs j "
                    "LEFT JOIN admin_journal a ON a.id=j.admin_operation_id "
                    "WHERE j.state='queued' AND j.send_until>:now AND j.next_attempt_at<=:now "
                    "ORDER BY (a.kind IS NOT DISTINCT FROM 'broadcast'), "
                    "(j.kind='admin_message'),j.kind,j.event_at,j.id LIMIT 1",
                    now=now,
                )
            if row:
                Worker(engine, send, lambda: datetime.now(UTC)).run(row["id"])
        if not args.watch:
            break
        sleep(1 if args.action == "mail" else 60)
    engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("local_auth_failed") from None
