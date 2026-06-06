"""Secret-zero: the bootstrap service-principal client secret used ONLY to read
Key Vault. It unlocks the vault, which holds every per-profile SP secret / PAT /
token.

Stored by default in the **OS keychain** (Windows Credential Manager, DPAPI-
encrypted, via ``keyring``) — set it with scripts/set-bootstrap-sp.py. The
``ENTRA_LOGIN_BOOTSTRAP_SECRET`` environment variable, if set, overrides the
keychain (opt in with ``set-bootstrap-sp.py --env``). The non-secret bootstrap
tenant_id / client_id live in the [bootstrap] section of entra-profiles.ini.

The secret is never written to any project/config tree and never returned to the
model.
"""
from __future__ import annotations

import os

import keyring
import keyring.errors

ENV_VAR = "ENTRA_LOGIN_BOOTSTRAP_SECRET"
SERVICE = "entra-login-bootstrap"  # keychain service name (default store)
USERNAME = "client-secret"


def get_bootstrap_secret() -> str | None:
    """The env var overrides if set; otherwise the OS keychain (default store). If the
    stored value is a `whc1:` blob (secret-zero was fingerprint-encrypted), it is
    decrypted here (which prompts a Hello gesture)."""
    val = os.environ.get(ENV_VAR)
    if not val:
        val = keyring.get_password(SERVICE, USERNAME)
    if val is None:
        return None
    from . import crypto  # lazy import to avoid any import cycle

    return crypto.decrypt_if_needed(val)


def bootstrap_secret_source() -> str | None:
    """Where the secret is coming from: 'env', 'keychain', or None."""
    if os.environ.get(ENV_VAR):
        return "env"
    if keyring.get_password(SERVICE, USERNAME):
        return "keychain"
    return None


def has_bootstrap_secret() -> bool:
    """Presence check only — does NOT decrypt (so it never prompts a gesture)."""
    return os.environ.get(ENV_VAR) is not None or keyring.get_password(SERVICE, USERNAME) is not None


def set_bootstrap_secret_keychain(value: str) -> None:
    keyring.set_password(SERVICE, USERNAME, value)


def delete_bootstrap_secret_keychain() -> bool:
    try:
        keyring.delete_password(SERVICE, USERNAME)
        return True
    except keyring.errors.PasswordDeleteError:
        return False
