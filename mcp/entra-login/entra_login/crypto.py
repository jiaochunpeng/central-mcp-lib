"""Client-side encryption layer.

Keep only **ciphertext** in Azure Key Vault (and, optionally, the local secret-zero),
unlocked by a gesture-gated backend (Windows Hello / TPM now; a USB key later). This
is what stops a Key Vault reader / management-group Contributor / admin from seeing
real secret values — they only ever see `whc1:...` blobs.

Reads **auto-detect** the `whc1:` blob marker, so encrypted and plaintext secrets can
coexist during migration. The backend is chosen by `[bootstrap] encryption` in the INI.
"""
from __future__ import annotations

from contextlib import contextmanager

from . import profiles
from .unlock.unlockers import Unlocker, get_unlocker

_BLOB_PREFIX = "whc1:"
_instances: dict[str, Unlocker] = {}


def _instance(backend: str) -> Unlocker:
    u = _instances.get(backend)
    if u is None:
        kwargs = {"use_pepper": second_factor_enabled()} if backend == "hello" else {}
        u = get_unlocker(backend, **kwargs)
        _instances[backend] = u
    return u


def configured_backend() -> str:
    return (profiles.load_bootstrap().encryption or "none").strip().lower()


def second_factor_enabled() -> bool:
    """True when [bootstrap] second_factor = keychain (fold the pepper into new hello blobs)."""
    return (profiles.load_bootstrap().second_factor or "").strip().lower() == "keychain"


def enabled() -> bool:
    return configured_backend() not in ("", "none")


def is_blob(value: object) -> bool:
    return isinstance(value, str) and value.startswith(_BLOB_PREFIX)


def encrypt(value: str) -> str:
    """Encrypt with the configured backend if enabled; pass through otherwise (and
    pass through values already encrypted). May prompt a gesture."""
    if not enabled() or is_blob(value):
        return value
    return _instance(configured_backend()).protect(value)


def decrypt_if_needed(value: str) -> str:
    """Decrypt a `whc1:` blob using the backend named in the blob; pass through
    anything else. May prompt a gesture."""
    if not is_blob(value):
        return value
    backend = value.split(":", 2)[1]
    return _instance(backend).unprotect(value)


@contextmanager
def session():
    """One gesture for everything encrypted/decrypted inside the block (e.g. a whole
    `login`, which may touch secret-zero + several profile secrets). No-op when the
    configured backend has no session (mock / none)."""
    backend = configured_backend()
    if backend in ("", "none"):
        yield
        return
    u = _instance(backend)
    u.enter_session()
    try:
        yield
    finally:
        u.exit_session()
