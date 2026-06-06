# Pluggable Secret Store + Second-Factor Pepper Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let entra-login store each profile's encrypted secret in Key Vault **or** locally (a file or an env var), selectable per profile, and add an optional second-factor "pepper" (a separately-stored secret in the OS keychain) folded into the Windows Hello key derivation.

**Architecture:** A `SecretStore` strategy + `get_store()` factory (mirrors the existing `Unlocker` pattern) abstracts *where* the `whc1:` blob lives; `KeyVaultStore` wraps the existing `vault.py`, `FileStore` uses `~/.entra-login/secrets.ini`, `EnvStore` uses explicit per-profile env var names. The pepper is a 32-byte keychain secret folded into `HelloUnlocker`'s HKDF and self-described per blob by a one-byte flag in the existing `params` field.

**Tech Stack:** Python 3.13, `uv`, `cryptography` (AES-GCM/HKDF), `keyring` (Windows Credential Manager), `configparser`, `pytest`. Spec: `docs/superpowers/specs/2026-06-05-pluggable-secret-store-and-pepper-design.md`.

---

## Pre-flight (read before Task 1)

- **Project root / CWD for all commands:** `C:/Users/jjiao/.agents/mcp/entra-login`. All `uv run pytest ...` commands run from there.
- **Branch / commit caveat:** the shared `~/.agents/mcp` repo currently has **unrelated WIP** on branch `fix-pii-snippet-leak` (`crmagent/*`, `pii/*` changes) plus this session's already-made entra-login change (`entra_login/unlock/hello_sign.ps1`, `scripts/hello-selftest.py`, the spec). Before committing, create a dedicated branch and **scope every `git add` to only the files named in that task** — never `git add -A`. Example one-time setup: `git -C C:/Users/jjiao/.agents/mcp checkout -b build-pluggable-secret-store`.
- **Existing tests still pass:** `uv run pytest -q` should be green before starting (currently `tests/test_crypto.py`, 5 tests).

## File Structure

| File | Create/Modify | Responsibility |
|---|---|---|
| `entra_login/profiles.py` | Modify | Add `secret_store`/`second_factor` (bootstrap) + `store`/`sp_secret_env`/`devops_pat_secret_env` (profile) + `store_for()`. |
| `entra_login/pepper.py` | Create | Get-or-create 32-byte pepper in the OS keychain. |
| `entra_login/unlock/unlockers.py` | Modify | `HelloUnlocker` folds pepper into HKDF; self-describing params flag. |
| `entra_login/crypto.py` | Modify | `second_factor_enabled()`; pass `use_pepper` to the hello unlocker. |
| `entra_login/secret_store.py` | Create | `SecretStore` ABC + `KeyVaultStore`/`FileStore`/`EnvStore` + `get_store()`. |
| `entra_login/server.py` | Modify | Route reads/exists through the store; conditional bootstrap gate; expose store info. |
| `scripts/set-secret.py` | Modify | Write via the configured store; env store prints instructions. |
| `entra_login/SERVER.md` | Modify | Document the new config + behavior. |
| `scripts/hello-selftest.py` | Modify | Optional manual pepper roundtrip. |
| `tests/test_pepper.py` | Create | Pepper module unit tests. |
| `tests/test_unlockers.py` | Create | Hello pepper flag/derivation tests (no hardware). |
| `tests/test_secret_store.py` | Create | Store backends + selection tests. |
| `tests/test_crypto.py` | Modify | `second_factor_enabled()` test. |

---

## Task 1: Config fields in `profiles.py`

**Files:**
- Modify: `entra_login/profiles.py`
- Test: `tests/test_secret_store.py` (created here, expanded in Task 5)

- [ ] **Step 1: Write the failing test**

Create `tests/test_secret_store.py`:

```python
from entra_login.profiles import BootstrapConfig, Profile, load_bootstrap, save_profile, get_profile


def test_bootstrap_reads_store_fields(tmp_path, monkeypatch):
    ini = tmp_path / "p.ini"
    ini.write_text(
        "[bootstrap]\ntenant_id=t\nclient_id=c\nsecret_store=file\nsecond_factor=keychain\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("ENTRA_PROFILES_FILE", str(ini))
    cfg = load_bootstrap()
    assert cfg.secret_store == "file"
    assert cfg.second_factor == "keychain"


def test_profile_store_fields_roundtrip(tmp_path, monkeypatch):
    ini = tmp_path / "p.ini"
    ini.write_text("[bootstrap]\ntenant_id=t\nclient_id=c\n", encoding="utf-8")
    monkeypatch.setenv("ENTRA_PROFILES_FILE", str(ini))
    save_profile(Profile(name="dev", store="env", sp_secret_env="DEV_SP", devops_pat_secret_env="DEV_PAT"))
    p = get_profile("dev")
    assert p.store == "env"
    assert p.sp_secret_env == "DEV_SP"
    assert p.devops_pat_secret_env == "DEV_PAT"


def test_store_for_resolution():
    assert Profile(name="a", store="env").store_for(BootstrapConfig(secret_store="file")) == "env"
    assert Profile(name="b").store_for(BootstrapConfig(secret_store="file")) == "file"
    assert Profile(name="c").store_for(BootstrapConfig()) == "keyvault"
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/test_secret_store.py -v`
Expected: FAIL — `TypeError: __init__() got an unexpected keyword argument 'secret_store'` (and `store`/`store_for` missing).

- [ ] **Step 3: Add the bootstrap fields**

In `entra_login/profiles.py`, in `class BootstrapConfig`, after the `encryption` field:

```python
    encryption: str = ""  # client-side encryption backend: none | hello | mock
    secret_store: str = ""  # default secret backend: keyvault | file | env  (empty -> keyvault)
    second_factor: str = ""  # none | keychain  (fold the pepper into new hello blobs)
```

In `load_bootstrap`, extend the returned `BootstrapConfig(...)`:

```python
    return BootstrapConfig(
        tenant_id=s.get("tenant_id", ""),
        client_id=s.get("client_id", ""),
        vault=s.get("vault", ""),
        encryption=s.get("encryption", ""),
        secret_store=s.get("secret_store", ""),
        second_factor=s.get("second_factor", ""),
    )
```

- [ ] **Step 4: Add the profile fields + `store_for`**

In `class Profile`, after `key_vault`:

```python
    key_vault: str = ""  # per-profile vault; falls back to BootstrapConfig.vault
    store: str = ""  # per-profile secret backend override: keyvault | file | env
    sp_secret_env: str = ""  # env var NAME holding the SP secret blob (env store)
    devops_pat_secret_env: str = ""  # env var NAME holding the PAT blob (env store)
```

Add a resolver method on `Profile` (next to `vault_for`):

```python
    def store_for(self, bootstrap: BootstrapConfig) -> str:
        """Resolve the secret backend: profile override -> bootstrap default -> keyvault."""
        return (self.store or bootstrap.secret_store or "keyvault").strip().lower()
```

In `public_dict`, add the new non-secret fields to the returned dict (after `key_vault`):

```python
            "key_vault": self.key_vault,
            "store": self.store,
            "sp_secret_env": self.sp_secret_env,
            "devops_pat_secret_env": self.devops_pat_secret_env,
```

In `_profile_from_section`, add to the `Profile(...)` call:

```python
        key_vault=s.get("key_vault", ""),
        store=s.get("store", ""),
        sp_secret_env=s.get("sp_secret_env", ""),
        devops_pat_secret_env=s.get("devops_pat_secret_env", ""),
```

In `_profile_to_dict`, add to the `d` dict (after `key_vault`):

```python
        "key_vault": p.key_vault,
        "store": p.store,
        "sp_secret_env": p.sp_secret_env,
        "devops_pat_secret_env": p.devops_pat_secret_env,
```

- [ ] **Step 5: Run the test to verify it passes**

Run: `uv run pytest tests/test_secret_store.py -v`
Expected: PASS (3 tests).

- [ ] **Step 6: Run the full suite (no regressions)**

Run: `uv run pytest -q`
Expected: PASS (existing 5 + new 3).

- [ ] **Step 7: Commit**

```bash
git -C C:/Users/jjiao/.agents/mcp add entra-login/entra_login/profiles.py entra-login/tests/test_secret_store.py
git -C C:/Users/jjiao/.agents/mcp commit -m "feat(entra-login): add secret_store/second_factor + env-name profile config"
```

---

## Task 2: `pepper.py` — keychain-backed second factor

**Files:**
- Create: `entra_login/pepper.py`
- Test: `tests/test_pepper.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_pepper.py`:

```python
from entra_login import pepper


def _fake_keyring(monkeypatch):
    store = {}
    monkeypatch.setattr(pepper.keyring, "get_password", lambda s, u: store.get((s, u)))
    monkeypatch.setattr(pepper.keyring, "set_password", lambda s, u, v: store.__setitem__((s, u), v))
    return store


def test_get_returns_none_when_absent(monkeypatch):
    _fake_keyring(monkeypatch)
    assert pepper.get() is None
    assert pepper.exists() is False


def test_get_or_create_is_idempotent(monkeypatch):
    _fake_keyring(monkeypatch)
    p1 = pepper.get_or_create()
    assert isinstance(p1, bytes) and len(p1) == 32
    p2 = pepper.get_or_create()
    assert p1 == p2
    assert pepper.exists() is True
    assert pepper.get() == p1
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/test_pepper.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'entra_login.pepper'`.

- [ ] **Step 3: Create the module**

Create `entra_login/pepper.py`:

```python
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
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `uv run pytest tests/test_pepper.py -v`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**

```bash
git -C C:/Users/jjiao/.agents/mcp add entra-login/entra_login/pepper.py entra-login/tests/test_pepper.py
git -C C:/Users/jjiao/.agents/mcp commit -m "feat(entra-login): add keychain-backed second-factor pepper"
```

---

## Task 3: Fold the pepper into `HelloUnlocker`

**Files:**
- Modify: `entra_login/unlock/unlockers.py`
- Test: `tests/test_unlockers.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_unlockers.py`:

```python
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
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/test_unlockers.py -v`
Expected: FAIL — `TypeError: __init__() got an unexpected keyword argument 'use_pepper'`.

- [ ] **Step 3: Update `HelloUnlocker`**

In `entra_login/unlock/unlockers.py`, replace the `HelloUnlocker.__init__` with the version below (adds `use_pepper` + a class flag constant) and add `_new_params`:

```python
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
```

Then replace the existing `_derive_key`:

```python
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
```

(Leave `_signature`, `_check_or_record_baseline`, `enter_session`, `exit_session`, `enroll`, `available`, `_fingerprint_path` unchanged.)

- [ ] **Step 4: Run the test to verify it passes**

Run: `uv run pytest tests/test_unlockers.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Run the full suite (no regressions)**

Run: `uv run pytest -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git -C C:/Users/jjiao/.agents/mcp add entra-login/entra_login/unlock/unlockers.py entra-login/tests/test_unlockers.py
git -C C:/Users/jjiao/.agents/mcp commit -m "feat(entra-login): fold optional pepper into HelloUnlocker (self-describing blobs)"
```

---

## Task 4: Wire `second_factor` config into `crypto.py`

**Files:**
- Modify: `entra_login/crypto.py`
- Test: `tests/test_crypto.py`

- [ ] **Step 1: Write the failing test**

Add to `tests/test_crypto.py`:

```python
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
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/test_crypto.py -k second_factor -v`
Expected: FAIL — `AttributeError: module 'entra_login.crypto' has no attribute 'second_factor_enabled'`.

- [ ] **Step 3: Add `second_factor_enabled` and pass `use_pepper`**

In `entra_login/crypto.py`, add after `configured_backend()`:

```python
def second_factor_enabled() -> bool:
    """True when [bootstrap] second_factor = keychain (fold the pepper into new hello blobs)."""
    return (profiles.load_bootstrap().second_factor or "").strip().lower() == "keychain"
```

Replace `_instance` with:

```python
def _instance(backend: str) -> Unlocker:
    u = _instances.get(backend)
    if u is None:
        kwargs = {"use_pepper": second_factor_enabled()} if backend == "hello" else {}
        u = get_unlocker(backend, **kwargs)
        _instances[backend] = u
    return u
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_crypto.py -v`
Expected: PASS (5 existing + 2 new). Decryption stays correct regardless of this flag because the blob's params flag — not `use_pepper` — decides whether the pepper is applied.

- [ ] **Step 5: Commit**

```bash
git -C C:/Users/jjiao/.agents/mcp add entra-login/entra_login/crypto.py entra-login/tests/test_crypto.py
git -C C:/Users/jjiao/.agents/mcp commit -m "feat(entra-login): enable pepper for the hello backend via [bootstrap] second_factor"
```

---

## Task 5: `secret_store.py` — the pluggable store

**Files:**
- Create: `entra_login/secret_store.py`
- Test: `tests/test_secret_store.py` (append)

- [ ] **Step 1: Write the failing test**

Append to `tests/test_secret_store.py`:

```python
import pytest

from entra_login.secret_store import (
    SecretStore, SecretStoreError, KeyVaultStore, FileStore, EnvStore, get_store,
)


def test_file_store_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRA_LOGIN_SECRETS_FILE", str(tmp_path / "secrets.ini"))
    prof = Profile(name="dev", sp_secret="entra-login-dev-sp")
    store = get_store(prof, BootstrapConfig(secret_store="file"))
    assert isinstance(store, FileStore)
    assert store.configured("sp") is True
    assert store.exists("sp") is False
    store.set("sp", "whc1:hello:AAA")
    assert store.exists("sp") is True
    assert store.get("sp") == "whc1:hello:AAA"
    with pytest.raises(SecretStoreError):
        store.get("devops-pat")  # not configured -> not present


def test_env_store(monkeypatch):
    prof = Profile(name="dev", sp_secret_env="DEV_SP_BLOB")
    store = get_store(prof, BootstrapConfig(secret_store="env"))
    assert isinstance(store, EnvStore)
    assert store.configured("sp") is True
    assert store.exists("sp") is False
    monkeypatch.setenv("DEV_SP_BLOB", "whc1:hello:BBB")
    assert store.exists("sp") is True
    assert store.get("sp") == "whc1:hello:BBB"
    with pytest.raises(SecretStoreError):
        store.set("sp", "x")  # read-only from the server


def test_get_store_selection():
    cfg = BootstrapConfig(secret_store="file")
    assert isinstance(get_store(Profile(name="a", store="keyvault", key_vault="https://v/"), cfg), KeyVaultStore)
    assert isinstance(get_store(Profile(name="b"), cfg), FileStore)
    assert isinstance(get_store(Profile(name="c"), BootstrapConfig()), KeyVaultStore)
    with pytest.raises(SecretStoreError):
        get_store(Profile(name="d", store="bogus"), cfg)


def test_kind_normalization(tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRA_LOGIN_SECRETS_FILE", str(tmp_path / "s.ini"))
    prof = Profile(name="dev", devops_pat_secret="entra-login-dev-devops-pat")
    store = get_store(prof, BootstrapConfig(secret_store="file"))
    store.set("devops_pat", "whc1:hello:CCC")     # underscore form
    assert store.get("devops-pat") == "whc1:hello:CCC"  # hyphen form
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/test_secret_store.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'entra_login.secret_store'`.

- [ ] **Step 3: Create the module**

Create `entra_login/secret_store.py`:

```python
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
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `uv run pytest tests/test_secret_store.py -v`
Expected: PASS (3 from Task 1 + 4 new = 7).

- [ ] **Step 5: Run the full suite**

Run: `uv run pytest -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git -C C:/Users/jjiao/.agents/mcp add entra-login/entra_login/secret_store.py entra-login/tests/test_secret_store.py
git -C C:/Users/jjiao/.agents/mcp commit -m "feat(entra-login): add pluggable SecretStore (keyvault/file/env) + factory"
```

---

## Task 6: Route `server.py` through the store

**Files:**
- Modify: `entra_login/server.py`
- Test: `tests/test_server_secret_for.py` (create)

- [ ] **Step 1: Write the failing test**

Create `tests/test_server_secret_for.py`:

```python
from entra_login import server, crypto, secret_store
from entra_login.profiles import BootstrapConfig, Profile


class _FakeStore(secret_store.SecretStore):
    def __init__(self, present):
        self._present = present
    def configured(self, kind): return True
    def exists(self, kind): return self._present
    def get(self, kind): return "plaintext-value"
    def set(self, kind, value): ...
    def describe(self): return "fake"


def test_secret_for_returns_value(monkeypatch):
    monkeypatch.setattr(server.secret_store, "get_store", lambda p, c: _FakeStore(present=True))
    monkeypatch.setattr(server.crypto, "decrypt_if_needed", lambda v: v)
    val = server._secret_for(Profile(name="dev", sp_secret="n"), BootstrapConfig(), "sp")
    assert val == "plaintext-value"


def test_secret_for_none_when_not_configured(monkeypatch):
    class _Unconfigured(_FakeStore):
        def configured(self, kind): return False
    monkeypatch.setattr(server.secret_store, "get_store", lambda p, c: _Unconfigured(present=False))
    val = server._secret_for(Profile(name="dev"), BootstrapConfig(), "devops_pat")
    assert val is None
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/test_server_secret_for.py -v`
Expected: FAIL — `AttributeError: module 'entra_login.server' has no attribute 'secret_store'` (import not added yet).

- [ ] **Step 3: Add the import**

In `entra_login/server.py`, change the package import line:

```python
from . import bootstrap, crypto, profiles, secret_store, vault
```

- [ ] **Step 4: Replace `_secret_for`**

Replace the existing `_secret_for` (lines ~31–37) with:

```python
def _secret_for(profile: profiles.Profile, cfg: profiles.BootstrapConfig, kind: str) -> str | None:
    """Fetch a profile secret from its configured store (keyvault/file/env), then decrypt
    if it is a whc1: blob (gesture). kind in {sp, devops_pat}. None if not configured."""
    store = secret_store.get_store(profile, cfg)
    if not store.configured(kind):
        return None
    return crypto.decrypt_if_needed(store.get(kind))
```

- [ ] **Step 5: Broaden the login error handling**

In `login`, change the `except vault.VaultError as e:` block (line ~92) to also catch store errors:

```python
    except (vault.VaultError, secret_store.SecretStoreError) as e:
        return {"ok": False, "error": str(e)}
    except RuntimeError as e:  # Hello/decryption failure or determinism tripwire
        return {"ok": False, "error": f"decryption failed: {e}"}
```

- [ ] **Step 6: Route `verify_vault_secret` through the store**

Replace the body of `verify_vault_secret` (after the `p is None` guard) with:

```python
    store = secret_store.get_store(p, cfg)
    if not store.configured(kind):
        return {"ok": False, "error": f"Profile has no '{kind}' secret configured."}
    try:
        present = store.exists(kind)
    except secret_store.SecretStoreError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "kind": kind, "store": store.describe(), "present": present}
```

- [ ] **Step 7: Make `profile_readiness` store-aware (bootstrap gate only for keyvault)**

Replace the bootstrap-readiness gate and the secret-checking loop in `profile_readiness`. After the `p is None` guard, use:

```python
    store = secret_store.get_store(p, cfg)
    backend = p.store_for(cfg)

    # The bootstrap SP is only needed to read Key Vault; local stores don't use it.
    if backend == "keyvault":
        bootstrap_ready = cfg.configured and bootstrap.has_bootstrap_secret()
        if not bootstrap_ready:
            return {
                "ok": False,
                "bootstrap_ready": False,
                "bootstrap_secret_source": bootstrap.bootstrap_secret_source(),
                "error": "Bootstrap SP not ready: set [bootstrap] tenant_id/client_id in "
                "entra-profiles.ini and the ENTRA_LOGIN_BOOTSTRAP_SECRET env var "
                "(scripts/set-bootstrap-sp.py).",
            }

    present: list[dict] = []
    missing: list[dict] = []
    for attr, kind in _KIND_FOR_ATTR.items():
        if not store.configured(kind):
            continue
        try:
            exists = store.exists(kind)
        except secret_store.SecretStoreError as e:
            return {"ok": False, "error": str(e)}
        (present if exists else missing).append({"kind": kind})

    return {
        "ok": True,
        "store": store.describe(),
        "ready": not missing,
        "present": present,
        "missing": missing,
        "create_commands": [_step_for(p, _ATTR_FOR_KIND[m["kind"]], store.describe()) for m in missing],
    }
```

Note `_KIND_FOR_ATTR` maps `sp_secret -> "sp"` and `devops_pat_secret -> "devops-pat"`; `store.configured(kind)` normalizes either form. Update `_step_for`'s signature in the next step so the `create_commands` call matches.

- [ ] **Step 8: Update `_step_for` to take a store label instead of a vault URL**

Replace `_step_for` (lines ~260–272) with:

```python
def _step_for(p: profiles.Profile, attr: str, store_label: str) -> dict:
    """The command to seed one of a profile's secrets in its configured store."""
    kind = _KIND_FOR_ATTR[attr]
    return {
        "kind": kind,
        "secret_name": getattr(p, attr),
        "store": store_label,
        "holds": _HOLDS[attr],
        "command": (
            f"! uv run --directory {SERVER_DIR} python scripts/set-secret.py "
            f"--profile {p.name} --kind {kind}"
        ),
    }
```

Update `_secret_steps` (lines ~275–277) to pass a store label:

```python
def _secret_steps(p: profiles.Profile, store_label: str) -> list[dict]:
    """One seeding command per secret the profile references."""
    return [_step_for(p, attr, store_label) for attr in _KIND_FOR_ATTR if getattr(p, attr)]
```

In `setup_profile`, replace the `vault_url = p.vault_for(cfg)` block and the return's `secrets_to_create`/`vault` usage:

```python
    store = secret_store.get_store(p, cfg)
    return {
        "ok": True,
        "profile": p.public_dict(),
        "store": store.describe(),
        "bootstrap_ready": (p.store_for(cfg) != "keyvault") or (cfg.configured and bootstrap.has_bootstrap_secret()),
        "secrets_to_create": _secret_steps(p, store.describe()),
        "next": [
            "Run each command in 'secrets_to_create' in your terminal (the ! runs it in this session).",
            "Then call profile_readiness('%s') to confirm all secrets exist." % name,
            "Then call login('%s')." % name,
        ],
    }
```

- [ ] **Step 9: Surface store config in `list_profiles`**

In `list_profiles`, add to the returned dict (after `"encryption_backend": ...`):

```python
        "secret_store_default": cfg.secret_store or "keyvault",
        "second_factor": cfg.second_factor or "none",
```

- [ ] **Step 10: Run the tests + full suite**

Run: `uv run pytest tests/test_server_secret_for.py -v`
Expected: PASS (2 tests).
Run: `uv run pytest -q`
Expected: PASS (all).

- [ ] **Step 11: Smoke-import the server (no syntax/wiring errors)**

Run: `uv run python -c "import entra_login.server; print('import ok')"`
Expected: prints `import ok`.

- [ ] **Step 12: Commit**

```bash
git -C C:/Users/jjiao/.agents/mcp add entra-login/entra_login/server.py entra-login/tests/test_server_secret_for.py
git -C C:/Users/jjiao/.agents/mcp commit -m "feat(entra-login): route login/verify/readiness/setup through the secret store"
```

---

## Task 7: Make `set-secret.py` store-aware

**Files:**
- Modify: `scripts/set-secret.py`
- Test: `tests/test_set_secret.py` (create)

- [ ] **Step 1: Write the failing test**

Create `tests/test_set_secret.py`:

```python
import importlib.util
from pathlib import Path

from entra_login.profiles import BootstrapConfig, Profile
from entra_login import secret_store


def _load_set_secret():
    path = Path(__file__).resolve().parent.parent / "scripts" / "set-secret.py"
    spec = importlib.util.spec_from_file_location("set_secret", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_persist_file_store(tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRA_LOGIN_SECRETS_FILE", str(tmp_path / "secrets.ini"))
    ss = _load_set_secret()
    store = secret_store.get_store(Profile(name="dev", sp_secret="entra-login-dev-sp"),
                                   BootstrapConfig(secret_store="file"))
    assert ss._persist(store, "sp", "whc1:hello:AAA") == 0
    assert store.get("sp") == "whc1:hello:AAA"


def test_persist_env_store_prints_and_does_not_store(capsys, monkeypatch):
    ss = _load_set_secret()
    store = secret_store.get_store(Profile(name="dev", sp_secret_env="DEV_SP_BLOB"),
                                   BootstrapConfig(secret_store="env"))
    rc = ss._persist(store, "sp", "whc1:hello:BBB")
    assert rc == 0
    out = capsys.readouterr().out
    assert "DEV_SP_BLOB" in out and "whc1:hello:BBB" in out
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/test_set_secret.py -v`
Expected: FAIL — `AttributeError: module 'set_secret' has no attribute '_persist'`.

- [ ] **Step 3: Rewrite `set-secret.py` to use the store**

Replace the entire body of `scripts/set-secret.py` with:

```python
"""Store a profile secret (SP client secret, DevOps PAT, token) in its configured store.

Run this yourself so the secret never enters the chat / model context. In Claude Code,
prefix with ``!``. Two forms:

  # by profile + kind (store + locator resolved from entra-profiles.ini)
  ! uv run --directory C:/Users/jjiao/.agents/mcp/entra-login python scripts/set-secret.py --profile beem-dev --kind sp
  ! ... scripts/set-secret.py --profile beem-dev --kind devops-pat

  # or explicit Key Vault + name (always the keyvault backend)
  ! ... scripts/set-secret.py https://my-vault.vault.azure.net/ entra-login-beem-prod-sp

The value is encrypted client-side first if [bootstrap] encryption is set (a Hello
gesture for the 'hello' backend), so only ciphertext is stored. For the env store, the
value cannot be persisted from here, so the exact command to set the variable is printed.
"""
import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from entra_login import crypto, profiles, secret_store, vault  # noqa: E402


def _persist(store, kind: str, blob: str) -> int:
    """Write the blob to the store, or (env store) print how to set it. Returns exit code."""
    label = "encrypted" if crypto.is_blob(blob) else "plaintext"
    if isinstance(store, secret_store.EnvStore):
        var = store.env_var(kind)
        print("This profile uses the env store, which can't be written from here. Set it yourself:")
        print(f'  PowerShell (this session):  $env:{var} = "{blob}"')
        print(f'  PowerShell (persistent):    setx {var} "{blob}"')
        print(f"(value is {label})")
        return 0
    try:
        store.set(kind, blob)
    except secret_store.SecretStoreError as e:
        print(f"Failed: {e}")
        return 1
    print(f"Stored '{kind}' via {store.describe()} ({label}).")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("vault_url", nargs="?")
    ap.add_argument("secret_name", nargs="?")
    ap.add_argument("--profile")
    ap.add_argument("--kind", choices=["sp", "devops-pat", "devops_pat"])
    args = ap.parse_args(argv)

    cfg = profiles.load_bootstrap()

    if args.profile:
        if not args.kind:
            print("--profile requires --kind {sp|devops-pat}.")
            return 2
        p = profiles.get_profile(args.profile)
        if p is None:
            print(f"No profile named '{args.profile}'.")
            return 1
        store = secret_store.get_store(p, cfg)
        if not store.configured(args.kind):
            print(f"Profile '{args.profile}' has no '{args.kind}' locator configured. Run setup_profile first.")
            return 1
        value = getpass.getpass(f"Value for {args.kind} of profile '{args.profile}' ({store.describe()}): ").strip()
        if not value:
            print("No value entered; aborting.")
            return 1
        return _persist(store, args.kind, crypto.encrypt(value))

    if args.vault_url and args.secret_name:
        if not cfg.configured:
            print("Bootstrap not configured: set [bootstrap] tenant_id/client_id in entra-profiles.ini first.")
            return 1
        value = getpass.getpass(f"Value for secret '{args.secret_name}' in {args.vault_url}: ").strip()
        if not value:
            print("No value entered; aborting.")
            return 1
        stored = crypto.encrypt(value)
        try:
            vault.set_secret(args.vault_url, cfg, args.secret_name, stored)
        except Exception as e:  # noqa: BLE001 — clean message, no secret involved
            print(f"Failed: {type(e).__name__}: {e}")
            return 1
        print(f"Stored '{args.secret_name}' in {args.vault_url} ({'encrypted' if crypto.is_blob(stored) else 'plaintext'}).")
        return 0

    print("usage: set-secret.py (--profile NAME --kind sp|devops-pat) | (<vault_url> <secret_name>)")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `uv run pytest tests/test_set_secret.py -v`
Expected: PASS (2 tests).

- [ ] **Step 5: Run the full suite**

Run: `uv run pytest -q`
Expected: PASS (all).

- [ ] **Step 6: Commit**

```bash
git -C C:/Users/jjiao/.agents/mcp add entra-login/scripts/set-secret.py entra-login/tests/test_set_secret.py
git -C C:/Users/jjiao/.agents/mcp commit -m "feat(entra-login): set-secret writes to the configured store (file/env/keyvault)"
```

---

## Task 8: Docs + manual pepper verification

**Files:**
- Modify: `entra_login/SERVER.md`
- Modify: `scripts/hello-selftest.py`

- [ ] **Step 1: Document the new config in `SERVER.md`**

Add a section to `entra_login/SERVER.md` (place near the existing encryption/secret docs). Use this content:

```markdown
## Secret storage backends

Each profile's secret blob can live in one of three stores, chosen by
`profile.store` with a `[bootstrap] secret_store` default (fallback: `keyvault`):

- `keyvault` — Azure Key Vault (needs the bootstrap SP). Central audit + recovery + cross-machine.
- `file` — `~/.entra-login/secrets.ini` (`[secrets]` section, name → `whc1:` blob). Path
  overridable with `$ENTRA_LOGIN_SECRETS_FILE`. No bootstrap SP needed.
- `env` — explicit env var names per profile (`sp_secret_env`, `devops_pat_secret_env`).
  `set-secret.py` cannot persist these; it prints the `$env:`/`setx` command to run.

The store only decides *where* the blob lives; encryption is orthogonal (`[bootstrap] encryption`).

## Second factor (pepper)

`[bootstrap] second_factor = keychain` folds a 32-byte random pepper (kept in the OS
keychain, service `entra-login-pepper`) into the Windows Hello key derivation. Because the
pepper lives in a different store than the ciphertext, the secret store alone cannot be
decrypted. Blobs are self-describing (a flag byte in the AAD-bound params), so enabling the
pepper does not break existing blobs, and a pepper-flagged blob with a missing keychain
pepper fails with a clear error. No recovery if the pepper is lost — back up the keychain
entry if the data is irreplaceable.
```

- [ ] **Step 2: Extend `hello-selftest.py` with an optional pepper roundtrip**

In `scripts/hello-selftest.py`, change the throwaway-INI line to enable the second factor and note it. Replace:

```python
_ini.write_text("[bootstrap]\nencryption=hello\n", encoding="utf-8")
```

with:

```python
import sys
_with_pepper = "--pepper" in sys.argv
_cfg = "[bootstrap]\nencryption=hello\n" + ("second_factor=keychain\n" if _with_pepper else "")
_ini.write_text(_cfg, encoding="utf-8")
```

And update the `main()` print to say which mode:

```python
    print("configured backend:", crypto.configured_backend(),
          "| second factor:", "on" if crypto.second_factor_enabled() else "off")
```

- [ ] **Step 3: Manual verification (one gesture; run in a FOREGROUND terminal)**

Run: `! uv run --directory C:/Users/jjiao/.agents/mcp/entra-login python scripts/hello-selftest.py --pepper`
Expected: `second factor: on`, one fingerprint scan, `roundtrip   : OK`. Confirms the real keychain pepper path end-to-end. (This is a human step — note it in the PR; it cannot run in CI.)

- [ ] **Step 4: Commit**

```bash
git -C C:/Users/jjiao/.agents/mcp add entra-login/entra_login/SERVER.md entra-login/scripts/hello-selftest.py
git -C C:/Users/jjiao/.agents/mcp commit -m "docs(entra-login): document secret stores + pepper; pepper self-test flag"
```

---

## Final verification

- [ ] Run the whole suite: `uv run pytest -q` — expected all green (test_crypto, test_pepper, test_unlockers, test_secret_store, test_server_secret_for, test_set_secret).
- [ ] `uv run python -c "import entra_login.server"` — clean import.
- [ ] Confirm defaults are non-breaking: with no `secret_store` / `second_factor` set, `get_store(...)` returns `KeyVaultStore` and `second_factor_enabled()` is `False` (existing behavior preserved).
- [ ] Manual (foreground terminal): `hello-selftest.py` with and without `--pepper` both print `roundtrip : OK`.
