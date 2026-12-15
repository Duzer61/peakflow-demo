"""Ответы Яндекса воспроизводятся в памяти, без ключей и внешней сети."""

import json
from typing import Any
from urllib.error import URLError

import pytest

from peakflow.auth import captcha
from peakflow.config import Settings, load_settings
from peakflow.errors import Rejected


def real_settings() -> Settings:
    return Settings(
        "development",
        captcha_mode="smartcaptcha",
        captcha_site_key="synthetic-public",
        captcha_secret="synthetic-private",
        captcha_hosts=("example.invalid",),
    )


class ValidationReply:
    """Ограниченное чтение ответа без HTTP и печати отправочного материала."""

    def __init__(self, result: object, status: int = 200) -> None:
        self.raw = json.dumps(result).encode()
        self.status = status

    def __enter__(self) -> ValidationReply:
        return self

    def __exit__(self, *args: Any) -> None:
        pass

    def read(self, limit: int) -> bytes:
        return self.raw[:limit]


class ValidationOpener:
    """Вернуть заданный ответ или сетевой отказ; сохранить только число вызовов."""

    def __init__(self, result: object, status: int = 200, error: bool = False) -> None:
        self.reply = ValidationReply(result, status)
        self.error = error
        self.calls = 0

    def open(self, request: Any, timeout: int) -> ValidationReply:
        self.calls += 1
        assert request.full_url == captcha.VALIDATE_URL
        assert request.method == "POST"
        assert request.data and b"secret=" in request.data
        assert timeout == captcha.VALIDATE_TIMEOUT_SECONDS
        if self.error:
            raise URLError("synthetic private response")
        return self.reply


@pytest.mark.parametrize(
    "result,status,expected",
    [
        ({"status": "ok", "host": "example.invalid"}, 200, None),
        ({"status": "ok", "host": "other.invalid"}, 200, "captcha_rejected"),
        ({"status": "ok", "host": ""}, 200, "captcha_unavailable"),
        ({"status": "ok"}, 200, "captcha_unavailable"),
        ({"status": "failed"}, 200, "captcha_rejected"),
        ({"status": "ok", "host": "example.invalid"}, 503, "captcha_unavailable"),
        ([], 200, "captcha_unavailable"),
        ({"status": "unexpected"}, 200, "captcha_unavailable"),
        ({"status": []}, 200, "captcha_unavailable"),
    ],
)
def test_only_explicit_success_on_configured_host_is_accepted(
    monkeypatch: pytest.MonkeyPatch,
    result: object,
    status: int,
    expected: str | None,
) -> None:
    opener = ValidationOpener(result, status)
    monkeypatch.setattr(captcha, "build_opener", lambda *args: opener)
    if expected:
        with pytest.raises(Rejected, match=expected):
            captcha.verify(real_settings(), "synthetic-token", "127.0.0.1")
    else:
        captcha.verify(real_settings(), "synthetic-token", "127.0.0.1")
    assert opener.calls == 1


def test_unavailable_validation_has_no_retry_or_private_output(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    opener = ValidationOpener({}, error=True)
    monkeypatch.setattr(captcha, "build_opener", lambda *args: opener)
    with pytest.raises(Rejected, match="captcha_unavailable"):
        captcha.verify(real_settings(), "synthetic-token", "127.0.0.1")
    assert opener.calls == 1
    assert "synthetic-private" not in caplog.text + str(capsys.readouterr())


@pytest.mark.parametrize("token", ["local-success", "local-unavailable", None])
def test_local_tokens_never_reach_real_provider(token: str | None) -> None:
    with pytest.raises(Rejected):
        captcha.verify(real_settings(), token, "127.0.0.1")


def test_test_runtime_ignores_external_modes_and_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PEAKFLOW_RUNTIME", "test")
    monkeypatch.setenv("PEAKFLOW_SMTP_MODE", "starttls")
    monkeypatch.setenv("PEAKFLOW_CAPTCHA_MODE", "smartcaptcha")
    settings = load_settings()
    assert settings.smtp_mode == "mailpit" and settings.captcha_mode == "local"
    assert settings.captcha_secret == settings.smtp_password == ""


def test_credentials_are_not_in_settings_repr() -> None:
    assert "synthetic-private" not in repr(real_settings())


@pytest.mark.parametrize("mode", ["starttls", "tls"])
def test_incomplete_smtp_configuration_fails_closed(mode: Any) -> None:
    with pytest.raises(ValueError, match="SMTP"):
        Settings("development", smtp_mode=mode)
