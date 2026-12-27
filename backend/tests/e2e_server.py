"""Изолированный сервер Playwright; тестовый mailbox не входит в продуктовую сборку."""

import logging
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from uuid import UUID, uuid4

import uvicorn
from alembic import command
from alembic.config import Config
from celery import Celery  # type: ignore[import-untyped]
from fastapi import Request
from sqlalchemy import Engine, create_engine, text

from peakflow.activity.service import Event as ActivityEvent
from peakflow.activity.service import record
from peakflow.admin.owner import change_owner
from peakflow.app import create_app
from peakflow.auth.passwords import password_hash
from peakflow.config import LOCAL_HOST, TEST_API_PORT, Settings
from peakflow.mail.limits import SMTPOutcome
from peakflow.mail.worker import Worker
from peakflow.reports.maintenance import cleanup, dispatch
from peakflow.reports.storage import Storage
from peakflow.security.encryption import decrypt

E2E_ADMIN_PASSWORD = "Admin browser synthetic phrase 2026"


def synthetic_accept(payload: dict[str, str | None]) -> SMTPOutcome:
    """Дать управляемый SMTP-исход только фиктивному адресу для проверки UI/очереди.

    Настоящий Mailpit и сетевые отказы проверяются backend-интеграциями. В E2E
    админки случайный обрыв до приветствия не должен подменять сценарий принятия
    сценарием сетевого отказа; весь claim/receipt/guarded итог Worker остаётся реальным.
    """
    address = payload.get("address") or ""
    return "accepted" if address.endswith("@example.invalid") else "failed"


def utc_now() -> datetime:
    """Получить текущий момент отдельно для каждой попытки."""
    return datetime.now(UTC)


class SyntheticControls:
    """Владеть engine тестовой схемы; эти методы не входят в образ приложения."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    async def mailbox(self, request: Request) -> dict[str, str | None]:
        """Вернуть код только вымышленного адреса из собственной тестовой схемы."""
        address = (await request.json())["email"]
        if not address.endswith("@example.invalid"):
            return {"code": None}
        with self.engine.connect() as db:
            rows = db.execute(
                text(
                    "SELECT m.id,p.ciphertext FROM mail_jobs m "
                    "JOIN mail_payloads p ON p.job_id=m.id WHERE m.kind='code' "
                    "ORDER BY m.event_at DESC"
                )
            ).all()
            for row in rows:
                payload = decrypt(bytes(row.ciphertext), str(row.id))
                if payload["address"] == address:
                    return {"code": payload["code"]}
        return {"code": None}

    def admin_fixture(self, with_activity: bool = False) -> dict[str, str]:
        """Подготовить вымышленные аккаунты только в одноразовой E2E-схеме."""
        owner, target = uuid4(), uuid4()
        owner_email = f"qa-owner-{owner.hex[:8]}@example.invalid"
        target_email = f"qa-user-{target.hex[:8]}@example.invalid"
        encoded = password_hash(E2E_ADMIN_PASSWORD)
        with self.engine.begin() as db:
            db.execute(
                text(
                    "INSERT INTO accounts(id,email,email_key,password_hash) "
                    "VALUES (:owner,:owner_email,:owner_email,:hash),"
                    "(:target,:target_email,:target_email,:hash)"
                ),
                {
                    "owner": owner,
                    "owner_email": owner_email,
                    "target": target,
                    "target_email": target_email,
                    "hash": encoded,
                },
            )
            db.execute(
                text(
                    "INSERT INTO measurements(id,account_id,measured_on,period,pef) "
                    "VALUES (:am,:target,CURRENT_DATE,'am',460),"
                    "(:pm,:target,CURRENT_DATE,'pm',480)"
                ),
                {"am": uuid4(), "pm": uuid4(), "target": target},
            )
        change_owner(self.engine, owner, owner_email, True, utc_now())
        if with_activity:
            self.seed_activity(target, target_email.split("@")[0], encoded)
        return {"owner_email": owner_email, "target_email": target_email, "target_id": str(target)}

    def seed_activity(self, target: UUID, prefix: str, encoded: str) -> None:
        """Вывести цель за границу недели и создать более одной страницы по фильтру."""
        with self.engine.begin() as db:
            db.execute(
                text("""
                    INSERT INTO accounts (id,email,email_key,password_hash,report_quota_exempt)
                    SELECT gen_random_uuid(), email, email, :hash, true
                    FROM (
                        SELECT :prefix || '-' || i || '@example.invalid' AS email
                        FROM generate_series(1, 25) i
                    ) AS synthetic
                """),
                {"prefix": prefix, "hash": encoded},
            )
            db.execute(
                text("UPDATE accounts SET report_quota_exempt=true WHERE id=:target"),
                {"target": target},
            )
        record(
            self.engine,
            ActivityEvent(target, "measurement_create", uuid4(), utc_now() - timedelta(days=8)),
        )

    def admin_drain(self, operation_id: UUID) -> dict[str, int]:
        """Провести Worker с управляемым SMTP-исходом только для тестовой операции."""
        with self.engine.connect() as db:
            jobs = db.scalars(
                text("SELECT id FROM mail_jobs WHERE admin_operation_id=:id"), {"id": operation_id}
            ).all()
        worker = Worker(self.engine, synthetic_accept, utc_now)
        for job in jobs:
            worker.run(job)
        return {"jobs": len(jobs)}

    def expire(self) -> dict[str, str]:
        """Принудительно отозвать сессии только изолированного E2E-сервера."""
        with self.engine.begin() as db:
            db.execute(text("UPDATE sessions SET revoked_at=:now"), {"now": datetime.now(UTC)})
        return {"state": "expired"}


class SyntheticReports(Thread):
    """Обслуживать реальную очередь отдельной E2E-схемы/тома, не development."""

    def __init__(self, engine: Engine, storage: Storage, queue: str) -> None:
        super().__init__(daemon=True)
        self.engine, self.storage, self.queue = engine, storage, queue
        self.done = Event()
        self.client = Celery("e2e-dispatch", broker=Settings("test").redis_url, backend=None)

    def publish(self, identity: str) -> None:
        self.client.send_task(
            "synthetic.report", args=[identity], queue=self.queue, ignore_result=True
        )

    def run(self) -> None:
        while not self.done.wait(0.5):
            try:
                now = datetime.now(UTC)
                cleanup(self.engine, self.storage, now)
                dispatch(self.engine, self.publish, now)
            except Exception:
                pass
        self.client.close()


def main() -> None:
    root = create_engine(Settings("test").database_url, hide_parameters=True)
    schema = "e2e_" + uuid4().hex
    with root.begin() as db:
        db.execute(text(f'CREATE SCHEMA "{schema}"'))
        db.execute(text(f'SET LOCAL search_path TO "{schema}"'))
        config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
        config.attributes["connection"] = db
        command.upgrade(config, "head")
    engine = create_engine(
        Settings("test").database_url,
        hide_parameters=True,
        connect_args={"options": f"-csearch_path={schema}"},
    )
    temporary = TemporaryDirectory(prefix="peakflow-e2e-pdf-")
    storage = Storage(Path(temporary.name))
    queue = "pdf-" + schema
    worker = subprocess.Popen(
        [
            sys.executable,
            str(Path(__file__).with_name("pdf_worker.py")),
            schema,
            temporary.name,
            queue,
        ],
        env={"PATH": os.defpath},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    reports = SyntheticReports(engine, storage, queue)
    reports.start()
    app = create_app(engine=engine, report_storage=storage)
    # Приватность событий отдельно проверяется pytest; не засорять отчёт E2E.
    logging.getLogger("peakflow.events").handlers = [logging.NullHandler()]

    controls = SyntheticControls(engine)
    app.add_api_route(
        "/api/__synthetic__/mailbox", controls.mailbox, methods=["POST"], include_in_schema=False
    )
    app.add_api_route(
        "/api/__synthetic__/expire", controls.expire, methods=["POST"], include_in_schema=False
    )

    app.add_api_route(
        "/api/__synthetic__/admin",
        controls.admin_fixture,
        methods=["POST"],
        include_in_schema=False,
    )
    app.add_api_route(
        "/api/__synthetic__/admin/drain/{operation_id}",
        controls.admin_drain,
        methods=["POST"],
        include_in_schema=False,
    )

    try:
        uvicorn.run(
            app,
            host=LOCAL_HOST,
            port=TEST_API_PORT,
            access_log=False,
            proxy_headers=False,
            log_level="warning",
        )
    finally:
        reports.done.set()
        reports.join(timeout=10)
        worker.terminate()
        try:
            worker.wait(timeout=10)
        except subprocess.TimeoutExpired:
            worker.kill()
            worker.wait(timeout=5)
        temporary.cleanup()
        engine.dispose()
        with root.begin() as db:
            db.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        root.dispose()


if __name__ == "__main__":
    main()
