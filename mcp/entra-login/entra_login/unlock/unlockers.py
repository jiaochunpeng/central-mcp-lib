"""Pluggable gesture-gated encryptors (ported from the validated winhello-crypto POC).

`Unlocker` owns the AEAD framing (AES-256-GCM; random per-blob salt + nonce; header
bound as AAD). Each backend implements `_derive_key(salt, params)` — a 32-byte key
gated by its hardware/gesture. `HelloUnlocker` also supports a one-gesture *session*:
sign once, reuse for every protect/unprotect in the block (so a `login` that touches
several secrets prompts the fingerprint only once).

Blob format (all ciphertext; safe to store in Azure Key Vault / on disk):
    whc1:<backend>:<base64( params_len[2] | params | salt[16] | nonce[12] | ct+tag )>
"""
from __future__ import annotations

import base64
import hashlib
import os
from abc import ABC, abstractmethod
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

_PREFIX = "whc1"
_SALT_LEN = 16
_NONCE_LEN = 12


def _hkdf(root: bytes, salt: bytes, info: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=info).derive(root)


class Unlocker(ABC):
    backend_id: str = "base"

    @abstractmethod
    def _derive_key(self, salt: bytes, params: bytes) -> bytes:
        """Return a 32-byte key for (salt, params), gated by the backend's gesture."""

    def _new_params(self) -> bytes:
        return b""

    def available(self) -> bool:
        return True

    def enroll(self) -> dict:
        return {}

    # One-gesture session — overridden by HelloUnlocker; no-op elsewhere.
    def enter_session(self) -> None:
        pass

    def exit_session(self) -> None:
        pass

    def _aad(self, backend: str, params: bytes) -> bytes:
        return f"{_PREFIX}:{backend}".encode() + b":" + params

    def protect(self, plaintext: str) -> str:
        params = self._new_params()
        salt = os.urandom(_SALT_LEN)
        nonce = os.urandom(_NONCE_LEN)
        key = self._derive_key(salt, params)
        ct = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), self._aad(self.backend_id, params))
        body = len(params).to_bytes(2, "big") + params + salt + nonce + ct
        return f"{_PREFIX}:{self.backend_id}:{base64.b64encode(body).decode()}"

    def unprotect(self, blob: str) -> str:
        try:
            prefix, backend, b64body = blob.split(":", 2)
        except ValueError:
            raise ValueError("not a whc1 blob")
        if prefix != _PREFIX:
            raise ValueError(f"unknown blob prefix {prefix!r}")
        if backend != self.backend_id:
            raise ValueError(f"blob backend {backend!r} != this unlocker {self.backend_id!r}")
        raw = base64.b64decode(b64body)
        if len(raw) < 2:
            raise ValueError("blob too short")
        plen = int.from_bytes(raw[:2], "big")
        off = 2 + plen
        if len(raw) < off + _SALT_LEN + _NONCE_LEN:
            raise ValueError("blob too short")
        params = raw[2:off]
        salt = raw[off:off + _SALT_LEN]
        nonce = raw[off + _SALT_LEN:off + _SALT_LEN + _NONCE_LEN]
        ct = raw[off + _SALT_LEN + _NONCE_LEN:]
        key = self._derive_key(salt, params)
        return AESGCM(key).decrypt(nonce, ct, self._aad(backend, params)).decode("utf-8")


class MockUnlocker(Unlocker):
    """SIMULATED key — software only, NO real protection. For tests/CI."""

    backend_id = "mock"
    _ROOT = b"entra-login/mock-root/NOT-SECRET"

    def _derive_key(self, salt: bytes, params: bytes) -> bytes:
        return _hkdf(self._ROOT, salt, b"whc-mock-aesgcm")


class HelloUnlocker(Unlocker):
    """Windows Hello + TPM. Key sealed in the TPM (non-exportable; not in the DPAPI
    password/domain-backup chain); each derive needs a live Hello gesture. Protects
    data **at rest** (a domain/system admin can't decrypt the blob offline or from
    another machine); PIN also satisfies Hello; **no recovery** if the TPM/Hello key
    is reset (use the USB-key backend for recovery). A determinism tripwire detects
    if Hello ever returns a different signature (which would mean silent data loss)."""

    backend_id = "hello"
    _CHALLENGE = b"entra-login/win-hello/v1/key-derivation-challenge"
    _PEPPER_FLAG = b"\x01"  # written into params when a pepper was folded in

    def __init__(self, key_name: str = "entra-login-hello", use_pepper: bool = False):
        from . import hello_bridge

        self._bridge = hello_bridge
        self._key_name = key_name
        self._use_pepper = use_pepper
        self._caching = False
        self._session_sig: bytes | None = None

    def _new_params(self) -> bytes:
        """Stamp a flag byte when this encryption uses the pepper, so the blob is
        self-describing on decrypt. Ensures the pepper exists before blobs depend on it."""
        if self._use_pepper:
            from .. import pepper

            pepper.get_or_create()
            return self._PEPPER_FLAG
        return b""

    def available(self) -> bool:
        return self._bridge.is_supported()

    def enroll(self) -> dict:
        return self._bridge.enroll(self._key_name)

    def enter_session(self) -> None:
        self._caching = True

    def exit_session(self) -> None:
        self._caching = False
        self._session_sig = None

    def _fingerprint_path(self) -> Path:
        return Path.home() / ".entra-login" / f"hello-sigfp-{self._key_name}.txt"

    def _signature(self) -> bytes:
        if self._session_sig is not None:
            return self._session_sig
        sig = self._bridge.sign(self._CHALLENGE, self._key_name)  # <-- fingerprint gesture
        self._check_or_record_baseline(sig)
        if self._caching:
            self._session_sig = sig
        return sig

    def _check_or_record_baseline(self, sig: bytes) -> None:
        digest = hashlib.sha256(sig).hexdigest()
        p = self._fingerprint_path()
        if p.exists():
            baseline = p.read_text(encoding="utf-8").strip()
            if baseline and digest != baseline:
                raise RuntimeError(
                    "Determinism tripwire: Windows Hello returned a different signature than "
                    "at enrollment. Existing blobs are likely undecryptable (probable OS/TPM "
                    "change). Do NOT trust this backend for irreplaceable data."
                )
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(digest, encoding="utf-8")

    def _derive_key(self, salt: bytes, params: bytes) -> bytes:
        ikm = self._signature()
        if params[:1] == self._PEPPER_FLAG:
            from .. import pepper

            pep = pepper.get()
            if pep is None:
                raise RuntimeError(
                    "this blob requires the second-factor pepper, but none was found in "
                    "the OS keychain (service 'entra-login-pepper'). Restore it or re-encrypt."
                )
            ikm = ikm + pep
        return _hkdf(ikm, salt, b"whc-hello-aesgcm")


class YubikeyUnlocker(Unlocker):
    """Placeholder for the portable USB-key backend (FIDO2 hmac-secret / age-plugin-
    yubikey). Implement `_derive_key(salt, params)` via `hmac-secret(salt)` gated by
    touch; store the credential id in `params` (via `_new_params`). The reserved
    params field means no blob-format migration, and a second key gives recovery."""

    backend_id = "yubikey"

    def _derive_key(self, salt: bytes, params: bytes) -> bytes:
        raise NotImplementedError("USB-key backend not built yet.")


_BACKENDS = {"mock": MockUnlocker, "hello": HelloUnlocker, "yubikey": YubikeyUnlocker}


def get_unlocker(backend: str, **kwargs) -> Unlocker:
    try:
        return _BACKENDS[backend](**kwargs)
    except KeyError:
        raise ValueError(f"unknown backend {backend!r}; choose from {sorted(_BACKENDS)}")
