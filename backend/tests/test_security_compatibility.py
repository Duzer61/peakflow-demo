"""Синтетические векторы сняты с исходной реализации до извлечения модулей."""

from uuid import UUID

import pytest

from peakflow.auth.passwords import HASHER, password_matches
from peakflow.diary.snapshot import history_cursor
from peakflow.errors import Rejected
from peakflow.security.encryption import decrypt, encrypt
from peakflow.security.primitives import canonical, digest, mac
from peakflow.security.signing import sign, unsign

PERMIT = {
    "v": 1,
    "key": "local-1",
    "id": "00000000-0000-4000-8000-000000000001",
    "browser": "00000000-0000-4000-8000-000000000002",
    "account": None,
    "security": None,
    "kind": "login",
    "target": None,
    "issued": 1793275200.0,
    "expires": 1793278800.0,
}
SIGNED_PERMIT = (
    "eyJhY2NvdW50IjpudWxsLCJicm93c2VyIjoiMDAwMDAwMDAtMDAwMC00MDAwLTgwMDAtMDAwMDAwMDAw"
    "MDAyIiwiZXhwaXJlcyI6MTc5MzI3ODgwMC4wLCJpZCI6IjAwMDAwMDAwLTAwMDAtNDAwMC04MDAwLTAw"
    "MDAwMDAwMDAwMSIsImlzc3VlZCI6MTc5MzI3NTIwMC4wLCJrZXkiOiJsb2NhbC0xIiwia2luZCI6Imxv"
    "Z2luIiwic2VjdXJpdHkiOm51bGwsInRhcmdldCI6bnVsbCwidiI6MX0.c47c2a20065b30e2f2d8a9e5"
    "18ec881c27544ba84b85a3f83eb39837d7cec78f"
)
CURSOR = {
    "purpose": "diary-history",
    "v": 1,
    "owner": "00000000-0000-4000-8000-000000000003",
    "context": {
        "range": {"start": "2026-10-01", "end": "2026-10-29", "timezone": "UTC"},
        "measurements_revision": 2,
        "comparison_revision": 3,
        "calculation_version": "synthetic",
    },
    "before": "2026-10-15",
}
SIGNED_CURSOR = (
    "eyJiZWZvcmUiOiIyMDI2LTEwLTE1IiwiY29udGV4dCI6eyJjYWxjdWxhdGlvbl92ZXJzaW9uIjoic3lu"
    "dGhldGljIiwiY29tcGFyaXNvbl9yZXZpc2lvbiI6MywibWVhc3VyZW1lbnRzX3JldmlzaW9uIjoyLCJy"
    "YW5nZSI6eyJlbmQiOiIyMDI2LTEwLTI5Iiwic3RhcnQiOiIyMDI2LTEwLTAxIiwidGltZXpvbmUiOiJV"
    "VEMifX0sIm93bmVyIjoiMDAwMDAwMDAtMDAwMC00MDAwLTgwMDAtMDAwMDAwMDAwMDAzIiwicHVycG9z"
    "ZSI6ImRpYXJ5LWhpc3RvcnkiLCJ2IjoxfQ.5e63616564a147b214198d866b62f0b9aa034a2cc86e2"
    "9bb94bfd590591917a2"
)
MAIL = {"code": "012345", "email": "test@example.invalid", "template": "код"}
ENVELOPE = (
    "000102030405060708090a0b57dde30937cc8b04d64cf9682baee752921dcc12402f05e2a0389744"
    "78dec20ced16737f3d3acbd429eb34bcb7c5774175f1714f51c1120e09f8def6861cf0027a02a987"
    "f67077175a8e4dafc4e6d60feb5498b2"
)
OLD_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=1$/wAhk15hMYNUl/hRW922vg$DWX29SfSHPG+xu2yVD6Pm0nQCj"
    "Os5whUZPWsgb6Xrx8"
)


@pytest.mark.parametrize(("payload", "signed"), [(PERMIT, SIGNED_PERMIT), (CURSOR, SIGNED_CURSOR)])
def test_old_signed_containers(payload: dict[str, object], signed: str) -> None:
    assert sign(payload) == signed
    assert unsign(signed) == payload
    with pytest.raises(ValueError, match="operation_expired"):
        unsign(signed + "0")


def test_old_cursor_requests_refresh_without_weakening_owner_validation() -> None:
    with pytest.raises(Rejected, match="read_context_changed"):
        history_cursor(SIGNED_CURSOR, UUID(str(CURSOR["owner"])))
    with pytest.raises(Rejected, match="cursor_invalid"):
        history_cursor(SIGNED_CURSOR, UUID(int=0))
    with pytest.raises(Rejected, match="cursor_invalid"):
        history_cursor(SIGNED_CURSOR + "0", UUID(str(CURSOR["owner"])))


def test_old_encrypted_envelope(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "peakflow.security.encryption.secrets.token_bytes", lambda size: bytes(range(size))
    )
    assert encrypt(MAIL, "synthetic-job").hex() == ENVELOPE
    assert decrypt(bytes.fromhex(ENVELOPE), "synthetic-job") == MAIL


def test_old_argon_and_primitives() -> None:
    assert (
        HASHER.time_cost,
        HASHER.memory_cost,
        HASHER.parallelism,
        HASHER.hash_len,
        HASHER.salt_len,
    ) == (3, 65536, 1, 32, 16)
    assert HASHER.type.name == "ID"
    assert password_matches(OLD_HASH, "Synthetic phrase 2026")
    assert not password_matches(OLD_HASH, "synthetic phrase 2026")
    assert canonical({"я": "🌿", "a": [1, None, True]}) == '{"a":[1,null,true],"я":"🌿"}'
    assert (
        digest("synthetic-token").hex()
        == "f06e194de9d2ad49576b401e6890ab835f65e522c25aaabb8a48e95a0186cfea"
    )
    assert (
        mac("otp", "flow:primary:1:012345").hex()
        == "8fd0e7fd8bb0226b130a010e7fcc6c3b3e107d3198d0feab77c9af5d4dc3af15"
    )
