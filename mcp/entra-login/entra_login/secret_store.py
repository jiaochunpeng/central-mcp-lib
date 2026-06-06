"""Pluggable per-profile secret storage.

The stored value is a ``whc1:`` blob (ciphertext) — or plaintext during migration;
encryption is handled separately by ``crypto.py``. A store is built from a profile and
resolves a *kind* ("sp" / "devops-pat") to its own locator (a Key Vault secret name, an
INI key, or an environment variable name). The backend is chosen per profile via
``Profile.store_for`` with a ``[bootstrap] secret_store`` default, falling back to
``keyvault`` to preserve the original behavior. No secret value is returned to the model.
"""
from __future__ import annotations

import configparser
import os
from abc import ABC, abstractmethod
from pathlib import Path

from . import vault
from .profiles import BootstrapConfig, Profile


class SecretStoreError(RuntimeError):
    pass


# kind -> (name attribute, env-var-name attribute)
_KIND_FIELD = {
    "sp": ("sp_secret", "sp_secret_env"),
    "devops-pat": ("devops_pat_secret", "devops_pat_secret_env"),
}


def _norm_kind(kind: str) -> str:
    k = (kind or "").strip().lower().replace("_", "-")
    if k not in _KIND_FIELD:
        raise SecretStoreError(f"unknown secret kind {kind!r}; expected one of {sorted(_KIND_FIELD)}")
    return k


class SecretStore(ABC):
    @abstractmethod
    def get(self, kind: str) -> str: ...
    @abstractmethod
    def exists(self, kind: str) -> bool: ...
    @abstractmethod
    def set(self, kind: str, value: str) -> None: ...
    @abstractmethod
    def configured(self, kind: str) -> bool:
        """True if the profile declares a locator for this kind (vs. exists = value present)."""
    @abstractmethod
    def describe(self) -> str: ...


class KeyVaultStore(SecretStore):
    def __init__(self, profile: Profile, cfg: BootstrapConfig):
        self._profile = profile
        self._cfg = cfg
        self._vault_url = profile.vault_for(cfg)

    def _name(self, kind: str) -> str:
        name = getattr(self._profile, _KIND_FIELD[_norm_kind(kind)][0])
        if not name:
            raise SecretStoreError(f"profile '{self._profile.name}' has no Key Vault secret name for '{kind}'")
        return name

    def configured(self, kind: str) -> bool:
        return bool(getattr(self._profile, _KIND_FIELD[_norm_kind(kind)][0]))

    def get(self, kind: str) -> str:
        try:
            return vault.get_secret(self._vault_url, self._cfg, self._name(kind))
        except vault.VaultError as e:
            raise SecretStoreError(str(e)) from e

    def exists(self, kind: str) -> bool:
        try:
            return vault.secret_exists(self._vault_url, self._cfg, self._name(kind))
        except vault.VaultError as e:
            raise SecretStoreError(str(e)) from e

    def set(self, kind: str, value: str) -> None:
        try:
            vault.set_secret(self._vault_url, self._cfg, self._name(kind), value)
        except vault.VaultError as e:
            raise SecretStoreError(str(e)) from e

    def describe(self) -> str:
        return f"keyvault ({self._vault_url})"


def secrets_file_path() -> Path:
    """Location of the local secrets INI. Override with ``$ENTRA_LOGIN_SECRETS_FILE``."""
    env = os.environ.get("ENTRA_LOGIN_SECRETS_FILE")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".entra-login" / "secrets.ini"


class FileStore(SecretStore):
    SECTION = "secrets"

    def __init__(self, profile: Profile, cfg: BootstrapConfig):
        self._profile = profile
        self._path = secrets_file_path()

    def _key(self, kind: str) -> str:
        name = getattr(self._profile, _KIND_FIELD[_norm_kind(kind)][0])
        if not name:
            raise SecretStoreError(f"profile '{self._profile.name}' has no secret name for '{kind}' (used as the INI key)")
        return name

    def _read(self) -> configparser.ConfigParser:
        p = configparser.ConfigParser()
        if self._path.exists():
            p.read(self._path, encoding="utf-8")
        return p

    def configured(self, kind: str) -> bool:
        return bool(getattr(self._profile, _KIND_FIELD[_norm_kind(kind)][0]))

    def get(self, kind: str) -> str:
        key = self._key(kind)
        p = self._read()
        if not p.has_option(self.SECTION, key):
            raise SecretStoreError(f"secret '{key}' not found in {self._path}")
        return p.get(self.SECTION, key)

    def exists(self, kind: str) -> bool:
        return self._read().has_option(self.SECTION, self._key(kind))

    def set(self, kind: str, value: str) -> None:
        key = self._key(kind)
        p = self._read()
        if not p.has_section(self.SECTION):
            p.add_section(self.SECTION)
        p.set(self.SECTION, key, value)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with open(self._path, "w", encoding="utf-8") as f:
            p.write(f)
        if os.name != "nt":
            try:
                os.chmod(self._path, 0o600)
            except OSError:
                pass

    def describe(self) -> str:
        return f"file ({self._path})"


class EnvStore(SecretStore):
    def __init__(self, profile: Profile, cfg: BootstrapConfig):
        self._profile = profile

    def env_var(self, kind: str) -> str:
        var = getattr(self._profile, _KIND_FIELD[_norm_kind(kind)][1])
        if not var:
            raise SecretStoreError(f"profile '{self._profile.name}' has no env var name for '{kind}' (set sp_secret_env / devops_pat_secret_env)")
        return var

    def configured(self, kind: str) -> bool:
        return bool(getattr(self._profile, _KIND_FIELD[_norm_kind(kind)][1]))

    def get(self, kind: str) -> str:
        var = self.env_var(kind)
        val = os.environ.get(var)
        if val is None:
            raise SecretStoreError(f"environment variable {var} is not set")
        return val

    def exists(self, kind: str) -> bool:
        return os.environ.get(self.env_var(kind)) is not None

    def set(self, kind: str, value: str) -> None:
        raise SecretStoreError(
            f"the env store is read-only from the server; set {self.env_var(kind)} yourself"
        )

    def describe(self) -> str:
        return "env"


_BACKENDS = {"keyvault": KeyVaultStore, "file": FileStore, "env": EnvStore}


def get_store(profile: Profile, cfg: BootstrapConfig) -> SecretStore:
    backend = profile.store_for(cfg)
    try:
        return _BACKENDS[backend](profile, cfg)
    except KeyError:
        raise SecretStoreError(f"unknown secret_store backend {backend!r}; choose from {sorted(_BACKENDS)}")
