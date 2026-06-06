"""Second-factor 'pepper': a random secret kept in the OS keychain, separate from the
secret store, folded into the Windows Hello key derivation.

Because it lives in a different location than the ciphertext (file / env / Key Vault),
possession of the secret store alone is not enough to decrypt — the keychain pepper is
also required. This is a real second factor (separate location), NOT security through
obscurity. The pepper is never returned to the model.
"""
from __future__ import annotations

import base64
import os

import keyring
import keyring.errors

SERVICE = "entra-login-pepper"
USERNAME = "pepper"
_LEN = 32


def get() -> bytes | None:
    """The raw pepper bytes, or None if not yet created."""
    val = keyring.get_password(SERVICE, USERNAME)
    return base64.b64decode(val) if val else None


def exists() -> bool:
    return bool(keyring.get_password(SERVICE, USERNAME))


def get_or_create() -> bytes:
    """Return the pepper, creating and storing 32 random bytes on first use."""
    existing = get()
    if existing is not None:
        return existing
    raw = os.urandom(_LEN)
    keyring.set_password(SERVICE, USERNAME, base64.b64encode(raw).decode())
    return raw


def delete() -> bool:
    try:
        keyring.delete_password(SERVICE, USERNAME)
        return True
    except keyring.errors.PasswordDeleteError:
        return False
