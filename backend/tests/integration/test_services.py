import importlib
import io
import os
import smtplib
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import pytest
from redis import Redis
from sqlalchemy import create_engine, text

from peakflow.config import Settings

pytestmark = [pytest.mark.integration, pytest.mark.allow_hosts(["127.0.0.1"])]


def test_postgres_transaction_rollback() -> None:
    engine = create_engine(Settings("test").database_url, echo=False)
    try:
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT current_database()")) == "peakflow_test"
            connection.execute(text("CREATE TEMP TABLE probe (value integer)"))
            connection.commit()
            connection.execute(text("INSERT INTO probe VALUES (7)"))
            connection.rollback()
            assert connection.scalar(text("SELECT count(*) FROM probe")) == 0
    finally:
        engine.dispose()


def test_fake_smtp_accepts_synthetic_message() -> None:
    with smtplib.SMTP(*Settings("test").smtp_address, timeout=5) as smtp:
        assert smtp.noop()[0] == 250
        assert (
            smtp.sendmail(
                "sender@example.invalid",
                ["recipient@example.invalid"],
                "Subject: synthetic bootstrap\r\n\r\nSynthetic stage 0 probe only.",
            )
            == {}
        )


def test_pdf_and_password_extensions_load_on_python314() -> None:
    # Проверка C-расширений и рендера, а не медицинского содержания будущего отчёта.
    argon2 = importlib.import_module("argon2")
    hasher = argon2.PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    encoded = hasher.hash("synthetic bootstrap password")
    assert hasher.verify(encoded, "synthetic bootstrap password")
    canvas = importlib.import_module("reportlab.pdfgen.canvas")
    output = io.BytesIO()
    document = canvas.Canvas(output)
    document.drawString(30, 30, "Synthetic bootstrap")
    document.save()
    assert output.getvalue().startswith(b"%PDF-")


def test_celery_prefork_executes_via_real_redis_without_backend() -> None:
    celery = importlib.import_module("celery")
    settings = Settings("test")
    probe_id = uuid4().hex
    key = f"stage0-probe-{probe_id}"
    queue = f"stage0-queue-{probe_id}"
    client = celery.Celery("probe-client", broker=settings.redis_url, backend=None)
    worker = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "celery",
            "-A",
            "celery_probe:app",
            "worker",
            "--pool=prefork",
            "--concurrency=1",
            "--loglevel=WARNING",
            "--without-gossip",
            "--without-mingle",
            "--without-heartbeat",
            "--queues",
            queue,
            "--hostname",
            f"probe-{probe_id}@localhost",
        ],
        env={"PATH": os.defpath, "PYTHONPATH": str(Path(__file__).parent)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        client.send_task("probe", args=[key], queue=queue, ignore_result=True)
        with Redis.from_url(settings.redis_url) as redis:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                assert worker.poll() is None, "Synthetic worker stopped before execution"
                if redis.get(key) == b"synthetic-ok":
                    break
                time.sleep(0.1)
            else:
                pytest.fail("Synthetic prefork task did not complete within 30 seconds")
            redis.delete(key)
        assert client.conf.result_backend is None
    finally:
        worker.terminate()
        try:
            worker.wait(timeout=10)
        except subprocess.TimeoutExpired:
            worker.kill()
            worker.wait(timeout=5)
        client.close()
