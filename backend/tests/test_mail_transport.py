"""SMTP-ответы и приватность на фиктивном транспорте без сети."""

import smtplib
from collections.abc import Buffer, Mapping
from functools import partial
from typing import Any

import pytest

from peakflow.config import Settings
from peakflow.mail.transport import prepare_message, send

SMTPReply = tuple[int, bytes] | Exception


@pytest.mark.parametrize(
    "template,subject,code",
    [
        ("registration_code", "Код регистрации", "012345"),
        ("recovery_code", "Код восстановления", "012345"),
        ("old_email_code", "Код для прежнего адреса", "012345"),
        ("new_email_code", "Код для нового адреса", "012345"),
        ("password_changed", "Пароль изменён", None),
        ("password_reset", "Пароль сброшен", None),
        ("email_changed", "Адрес электронной почты изменён", None),
        ("account_deleted", "Аккаунт удалён", None),
        (None, "Код подтверждения", "012345"),
        (None, "Изменение безопасности аккаунта", None),
    ],
)
def test_builtin_mail_has_bilingual_alternatives(
    template: str | None, subject: str, code: str | None
) -> None:
    message = prepare_message(
        {"address": "person@example.invalid", "template": template, "code": code},
        Settings("test"),
    )
    assert str(message["Subject"]).startswith(f"ПикДневник - {subject} / PikDnevnik - ")
    assert message.get_content_type() == "multipart/alternative"
    plain, html = list(message.iter_parts())
    assert plain.get_content_type() == "text/plain"
    assert html.get_content_type() == "text/html"
    assert 'lang="ru"' in html.get_content() and 'lang="en"' in html.get_content()
    assert '>ПикДневник</span> / <span lang="en">PikDnevnik</span>' in html.get_content()
    assert subject in plain.get_content() and subject in html.get_content()
    if code is not None:
        assert f"Код: {code}" in plain.get_content()
        assert f"Code: {code}" in plain.get_content()
        assert html.get_content().count(code) == 1
        assert code not in str(message["Subject"])


def test_operator_draft_has_equivalent_plain_and_safe_html_parts() -> None:
    body = "Первая строка\nSecond line\n\n<b>Literal operator text</b>"
    subject = "Peakflow & test"
    message = prepare_message(
        {
            "address": "person@example.invalid",
            "kind": "admin_message",
            "subject": subject,
            "body": body,
        },
        Settings("test"),
    )
    assert str(message["Subject"]) == subject
    assert message.get_content_type() == "multipart/alternative"
    plain, html = list(message.iter_parts())
    assert plain.get_content_type() == "text/plain"
    assert plain.get_content().removesuffix("\n") == body
    assert html.get_content_type() == "text/html"
    content = html.get_content()
    assert "Peakflow &amp; test</h1>" in content
    assert "Первая строка<br>Second line</p>" in content
    assert "&lt;b&gt;Literal operator text&lt;/b&gt;</p>" in content
    assert "<b>" not in content


def test_legacy_notice_with_explicit_body_stays_plain() -> None:
    body = "Legacy notice"
    message = prepare_message(
        {"address": "person@example.invalid", "kind": "security_notice", "body": body},
        Settings("test"),
    )
    assert message.get_content_type() == "text/plain"
    assert message.get_content().removesuffix("\n") == body


class ScriptedSMTP(smtplib.SMTP):
    """Исполнить штатный smtplib по сценарию ответов, без сокетов и сети."""

    def __init__(self, replies: Mapping[str, SMTPReply], *args: Any, **kwargs: Any) -> None:
        super().__init__(local_hostname="synthetic.invalid")
        self.replies = replies
        self.command = "connect"
        self.getreply()

    def send(self, data: str | Buffer) -> None:
        command = (data if isinstance(data, str) else bytes(data)).split()[0]
        self.command = (command.decode("ascii") if isinstance(command, bytes) else command).lower()
        failure = self.replies.get("send_" + self.command)
        if isinstance(failure, Exception):
            raise failure

    def getreply(self) -> tuple[int, bytes]:
        reply = self.replies.get(self.command, (250, b"Synthetic OK"))
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.mark.parametrize("phase", ["connect", "ehlo", "helo", "mail", "rcpt"])
@pytest.mark.parametrize(
    "failure", [ConnectionRefusedError, TimeoutError, smtplib.SMTPServerDisconnected]
)
def test_network_failure_before_data_is_retryable(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    phase: str,
    failure: type[Exception],
) -> None:
    replies: dict[str, SMTPReply] = {phase: failure("SYNTHETIC-PRIVATE-SMTP")}
    if phase == "helo":
        replies["ehlo"] = (500, b"Synthetic unsupported EHLO")
    monkeypatch.setattr(smtplib, "SMTP", partial(ScriptedSMTP, replies))
    assert send({"address": "person@example.invalid", "body": "Synthetic mail"}) == "temporary"
    assert "SYNTHETIC-PRIVATE-SMTP" not in caplog.text
    output = capsys.readouterr()
    assert "SYNTHETIC-PRIVATE-SMTP" not in output.out + output.err


@pytest.mark.parametrize("phase", ["send_data", "data", "send_from:", "from:"])
def test_lost_data_reply_remains_unknown(monkeypatch: pytest.MonkeyPatch, phase: str) -> None:
    monkeypatch.setattr(
        smtplib,
        "SMTP",
        partial(ScriptedSMTP, {"data": (354, b"Synthetic continue"), phase: TimeoutError()}),
    )
    assert send({"address": "person@example.invalid", "body": "Synthetic mail"}) == "unknown"


@pytest.mark.parametrize("phase", ["connect", "ehlo", "mail", "rcpt", "data", "from:"])
@pytest.mark.parametrize("code,expected", [(451, "temporary"), (550, "failed")])
def test_explicit_rejection_keeps_smtp_classification(
    monkeypatch: pytest.MonkeyPatch, phase: str, code: int, expected: str
) -> None:
    replies: dict[str, SMTPReply] = {
        "data": (354, b"Synthetic continue"),
        "quit": (221, b"Synthetic bye"),
        phase: (code, b"SYNTHETIC-PRIVATE-SMTP"),
    }
    if phase in {"connect", "ehlo"}:
        replies[phase] = smtplib.SMTPResponseException(code, b"SYNTHETIC-PRIVATE-SMTP")
    monkeypatch.setattr(smtplib, "SMTP", partial(ScriptedSMTP, replies))
    assert send({"address": "person@example.invalid", "body": "Synthetic mail"}) == expected


@pytest.mark.parametrize(
    "failure", [smtplib.SMTPResponseException(421, b"SYNTHETIC-PRIVATE-SMTP"), TimeoutError()]
)
def test_quit_failure_after_acceptance_never_retries(
    monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    monkeypatch.setattr(
        smtplib,
        "SMTP",
        partial(ScriptedSMTP, {"data": (354, b"Synthetic continue"), "quit": failure}),
    )
    assert send({"address": "person@example.invalid", "code": "123456"}) == "accepted"


def test_explicit_temporary_rejection_is_safe_and_private(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        smtplib, "SMTP", partial(ScriptedSMTP, {"data": (450, b"SYNTHETIC-PRIVATE-SMTP")})
    )
    assert send({"address": "person@example.invalid", "code": "123456"}) == "temporary"
    assert "SYNTHETIC-PRIVATE-SMTP" not in caplog.text
    output = capsys.readouterr()
    assert "SYNTHETIC-PRIVATE-SMTP" not in output.out + output.err


def test_external_recipient_rejected_without_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(smtplib, "SMTP", None)
    assert send({"address": "synthetic@example.com", "code": None}) == "failed"


def test_quit_response_cannot_make_unknown_data_retryable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        smtplib,
        "SMTP",
        partial(
            ScriptedSMTP,
            {
                "data": (354, b"Synthetic continue"),
                "from:": TimeoutError(),
                "quit": (421, b"SYNTHETIC-PRIVATE-SMTP"),
            },
        ),
    )
    assert send({"address": "person@example.invalid", "body": "Synthetic message"}) == "unknown"
