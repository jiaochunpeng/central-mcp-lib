"""Crypto-layer tests using the software 'mock' backend — no hardware / gesture,
so they run in CI. The real 'hello' backend is validated manually via a login."""
from pathlib import Path

from entra_login import crypto


def _ini(tmp_path: Path, backend: str) -> str:
    p = tmp_path / "p.ini"
    p.write_text(
        f"[bootstrap]\ntenant_id=t\nclient_id=c\nvault=https://v/\nencryption={backend}\n",
        encoding="utf-8",
    )
    return str(p)


def test_disabled_passthrough(tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRA_PROFILES_FILE", _ini(tmp_path, "none"))
    crypto._instances.clear()
    assert crypto.enabled() is False
    assert crypto.encrypt("hello") == "hello"  # no-op when disabled
    assert crypto.decrypt_if_needed("hello") == "hello"


def test_mock_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRA_PROFILES_FILE", _ini(tmp_path, "mock"))
    crypto._instances.clear()
    assert crypto.enabled() is True
    blob = crypto.encrypt("super-secret")
    assert blob.startswith("whc1:mock:")
    assert crypto.decrypt_if_needed(blob) == "super-secret"


def test_decrypt_passes_through_plaintext(tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRA_PROFILES_FILE", _ini(tmp_path, "mock"))
    crypto._instances.clear()
    assert crypto.decrypt_if_needed("not-a-blob") == "not-a-blob"  # mixed state OK


def test_already_encrypted_not_double_encrypted(tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRA_PROFILES_FILE", _ini(tmp_path, "mock"))
    crypto._instances.clear()
    blob = crypto.encrypt("x")
    assert crypto.encrypt(blob) == blob  # passthrough on existing whc1 blob


def test_session_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRA_PROFILES_FILE", _ini(tmp_path, "mock"))
    crypto._instances.clear()
    with crypto.session():
        blob = crypto.encrypt("in-session")
        assert crypto.decrypt_if_needed(blob) == "in-session"


def test_second_factor_enabled_reads_config(tmp_path, monkeypatch):
    ini = tmp_path / "p.ini"
    ini.write_text("[bootstrap]\nsecond_factor=keychain\n", encoding="utf-8")
    monkeypatch.setenv("ENTRA_PROFILES_FILE", str(ini))
    assert crypto.second_factor_enabled() is True


def test_second_factor_disabled_by_default(tmp_path, monkeypatch):
    ini = tmp_path / "p.ini"
    ini.write_text("[bootstrap]\ntenant_id=t\n", encoding="utf-8")
    monkeypatch.setenv("ENTRA_PROFILES_FILE", str(ini))
    assert crypto.second_factor_enabled() is False
