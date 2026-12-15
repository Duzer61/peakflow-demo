import pytest

from peakflow.config import Settings, load_settings


def test_profiles_use_separate_databases() -> None:
    assert "55431/peakflow_dev" in Settings("development").database_url
    assert "55432/peakflow_test" in Settings("test").database_url
    assert Settings("development").redis_url != Settings("test").redis_url


def test_rejects_production_before_application_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PEAKFLOW_RUNTIME", "production")
    with pytest.raises(ValueError, match="Stage 0"):
        load_settings()


def test_test_profile_ignores_external_addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PEAKFLOW_RUNTIME", "test")
    monkeypatch.setenv("DATABASE_URL", "postgresql://example.invalid/forbidden")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.invalid")
    settings = load_settings()
    assert "127.0.0.1:55432/peakflow_test" in settings.database_url
    assert settings.smtp_address == ("127.0.0.1", 51026)
    assert Settings("development").smtp_address == ("127.0.0.1", 51025)


def test_stage_can_use_one_https_dns_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PEAKFLOW_RUNTIME", "stage")
    monkeypatch.setenv("PEAKFLOW_STAGE_HTTPS_HOST", "probe.example.invalid")
    settings = load_settings()
    assert settings.origin == "https://probe.example.invalid"
    assert settings.smtp_address == ("mailpit", 1025)

    monkeypatch.delenv("PEAKFLOW_STAGE_HTTPS_HOST")
    assert load_settings().origin == "https://127.0.0.1:18443"


@pytest.mark.parametrize(
    "value",
    [
        "*.example.invalid",
        "127.0.0.1",
        "https://example.invalid",
        "example.invalid:443",
        "example.invalid/path",
        "example.invalid,elsewhere.invalid",
        "example.invalid@example.org",
        "example.invalid\n",
    ],
)
def test_stage_rejects_noncanonical_https_host(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("PEAKFLOW_RUNTIME", "stage")
    monkeypatch.setenv("PEAKFLOW_STAGE_HTTPS_HOST", value)
    with pytest.raises(ValueError, match="Invalid stage HTTPS host"):
        load_settings()


def test_review_is_persistent_and_separate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PEAKFLOW_RUNTIME", "test")
    monkeypatch.setenv("PEAKFLOW_LOCAL_REVIEW", "1")
    review = load_settings()
    assert review.database_url.endswith("127.0.0.1:55431/peakflow_review")
    assert review.redis_url == "redis://127.0.0.1:56379/2"
    assert review.smtp_address == Settings("test").smtp_address
    assert review.origin == "http://127.0.0.1:5174"
    assert review.cookie_prefix not in {
        Settings("test").cookie_prefix,
        Settings("development").cookie_prefix,
    }
    assert review.report_directory.name == "reports-review"


@pytest.mark.parametrize("runtime", ["development", "stage"])
def test_review_rejects_other_profiles(monkeypatch: pytest.MonkeyPatch, runtime: str) -> None:
    monkeypatch.setenv("PEAKFLOW_RUNTIME", runtime)
    monkeypatch.setenv("PEAKFLOW_LOCAL_REVIEW", "1")
    with pytest.raises(ValueError, match="review"):
        load_settings()


def test_review_cannot_enable_external_adapters(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PEAKFLOW_RUNTIME", "test")
    monkeypatch.setenv("PEAKFLOW_LOCAL_REVIEW", "1")
    monkeypatch.setenv("PEAKFLOW_SMTP_MODE", "tls")
    monkeypatch.setenv("PEAKFLOW_CAPTCHA_MODE", "smartcaptcha")
    review = load_settings()
    assert review.smtp_mode == "mailpit"
    assert review.captcha_mode == "local"


def test_review_rejects_mistyped_selector(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PEAKFLOW_RUNTIME", "test")
    monkeypatch.setenv("PEAKFLOW_LOCAL_REVIEW", "yes")
    with pytest.raises(ValueError, match="review"):
        load_settings()


def test_review_rejects_conflicting_web_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PEAKFLOW_RUNTIME", "test")
    monkeypatch.setenv("PEAKFLOW_LOCAL_REVIEW", "1")
    monkeypatch.setenv("PEAKFLOW_E2E_WEB_PORT", "5173")
    with pytest.raises(ValueError, match="review"):
        load_settings()
