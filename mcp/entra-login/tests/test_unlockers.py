import pytest

from entra_login.unlock.unlockers import HelloUnlocker
from entra_login import pepper as pepper_mod


class _FakeBridge:
    def sign(self, challenge, key_name):
        return b"deterministic-fake-signature-bytes-32!"  # stand-in for the TPM signature


def _make(monkeypatch, tmp_path, use_pepper, pepper_value):
    u = HelloUnlocker(use_pepper=use_pepper)
    u._bridge = _FakeBridge()
    monkeypatch.setattr(u, "_fingerprint_path", lambda: tmp_path / "fp.txt")
    monkeypatch.setattr(pepper_mod, "get", lambda: pepper_value)
    monkeypatch.setattr(pepper_mod, "get_or_create", lambda: pepper_value or b"")
    return u


def test_roundtrip_with_pepper(monkeypatch, tmp_path):
    u = _make(monkeypatch, tmp_path, use_pepper=True, pepper_value=b"P" * 32)
    blob = u.protect("super-secret")
    # params flag byte present (len(params)=1) -> body byte[2] is the flag 0x01
    import base64
    body = base64.b64decode(blob.split(":", 2)[2])
    assert int.from_bytes(body[:2], "big") == 1 and body[2:3] == b"\x01"
    assert u.unprotect(blob) == "super-secret"


def test_missing_pepper_raises_clear_error(monkeypatch, tmp_path):
    enc = _make(monkeypatch, tmp_path, use_pepper=True, pepper_value=b"P" * 32)
    blob = enc.protect("x")
    dec = _make(monkeypatch, tmp_path, use_pepper=False, pepper_value=None)  # pepper gone
    with pytest.raises(RuntimeError, match="second-factor pepper"):
        dec.unprotect(blob)


def test_old_blob_without_flag_still_decrypts(monkeypatch, tmp_path):
    plain = _make(monkeypatch, tmp_path, use_pepper=False, pepper_value=None)
    blob = plain.protect("legacy")  # params empty, no flag
    withpep = _make(monkeypatch, tmp_path, use_pepper=True, pepper_value=b"P" * 32)
    assert withpep.unprotect(blob) == "legacy"  # flag unset -> pepper not applied
