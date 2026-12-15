import pytest

from peakflow.auth.email import canonical_email
from peakflow.auth.password_attempts import prepare_passwords
from peakflow.auth.passwords import HASHER, password_matches, validate_password
from peakflow.errors import Rejected

RANKED_COMMON_PASSWORD = "123456789012345"
FOUR_CHARACTERS_PASSWORD = "😀🙃éÉ" * 4


def test_email_key_has_one_canonical_form() -> None:
    assert canonical_email("  Te\u0301st@ПРИМЕР.INVALID  ") == (
        "Tést@xn--e1afmkfd.invalid",
        "tést@xn--e1afmkfd.invalid",
    )
    for value in ("x", "a@@b.invalid", "a b@example.invalid", "a@localhost", "a\n@example.invalid"):
        with pytest.raises(ValueError):
            canonical_email(value)


def test_password_is_unicode_phrase_without_normalization() -> None:
    validate_password("  Синтетическая фраза  ")
    validate_password("😀" * 16)
    for value in ("short", "x" * 65, "PASSWORD123456", " " * 12):
        with pytest.raises(ValueError):
            validate_password(value)


def test_ranked_common_password_is_rejected_when_chosen() -> None:
    with pytest.raises(ValueError, match="^password_rejected$"):
        validate_password(RANKED_COMMON_PASSWORD)
    validate_password(f"тест-{RANKED_COMMON_PASSWORD}-🔒")


def test_existing_common_password_still_verifies() -> None:
    existing_hash = HASHER.hash(RANKED_COMMON_PASSWORD)
    assert password_matches(existing_hash, RANKED_COMMON_PASSWORD)


def test_short_new_password_needs_five_distinct_code_points() -> None:
    for length in (12, 15):
        with pytest.raises(Rejected, match="^password_distinct_characters$"):
            prepare_passwords(None, None, FOUR_CHARACTERS_PASSWORD[:length])
    validate_password(FOUR_CHARACTERS_PASSWORD[:14] + "!")
    validate_password(FOUR_CHARACTERS_PASSWORD)


def test_existing_short_password_with_four_characters_still_verifies() -> None:
    existing_password = FOUR_CHARACTERS_PASSWORD[:15]
    assert password_matches(HASHER.hash(existing_password), existing_password)


class ConcurrentArgonProbe:
    """Удержать дорогие вызовы, чтобы обнаружить раздельные лимиты hash и verify."""

    def __init__(self) -> None:
        from threading import Barrier, Event, Lock

        self.start = Barrier(6)
        self.two, self.third, self.release = Event(), Event(), Event()
        self.lock = Lock()
        self.active = 0

    def enter(self) -> None:
        with self.lock:
            self.active += 1
            if self.active == 2:
                self.two.set()
            if self.active > 2:
                self.third.set()
        assert self.release.wait(5)
        with self.lock:
            self.active -= 1

    def hash(self, value: str) -> str:
        self.enter()
        return "synthetic-hash"

    def verify(self, encoded: str, value: str) -> bool:
        self.enter()
        return True

    def run(self, kind: str) -> None:
        from peakflow.auth.passwords import password_hash, password_matches

        self.start.wait(5)
        if kind == "hash":
            password_hash("Synthetic phrase 2026")
        else:
            password_matches("synthetic-hash", "Synthetic phrase 2026")


def test_hash_and_verify_share_one_memory_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    from concurrent.futures import ThreadPoolExecutor

    probe = ConcurrentArgonProbe()
    monkeypatch.setattr("peakflow.auth.passwords.HASHER", probe)
    with ThreadPoolExecutor(6) as pool:
        pending = [pool.submit(probe.run, kind) for kind in ["hash", "verify"] * 3]
        try:
            assert probe.two.wait(5)
            assert not probe.third.wait(0.1)
        finally:
            probe.release.set()
        for task in pending:
            task.result()
    assert not probe.third.is_set()
