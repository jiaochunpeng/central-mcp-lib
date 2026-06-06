# Pluggable secret store + second-factor pepper — design

**Date:** 2026-06-05
**Component:** `entra-login` MCP server (`~/.agents/mcp/entra-login`)
**Status:** Approved design, pending implementation plan

## 1. Overview

entra-login currently stores every per-profile secret (service-principal client
secret, Azure DevOps PAT) in **Azure Key Vault**, fetched at `login` time via a
bootstrap service principal. A prior change added optional **client-side encryption**
(`whc1:` blobs, Windows Hello / TPM backend) so Key Vault holds only ciphertext.

This design adds two capabilities:

1. **Pluggable secret storage** — the encrypted `whc1:` blob (or plaintext, during
   migration) can live in Key Vault **or** locally: a **file** (`~/.entra-login/secrets.ini`)
   or an **environment variable**. The backend is selected per profile with a global
   default. Key Vault stays available; **local is the default we adopt now**.
2. **Real second factor (pepper)** — a separately-stored random secret folded into the
   Hello key derivation, so possession of the ciphertext store alone is not enough to
   decrypt. This is a genuine second factor (separate location), **not** security through
   obscurity (no hardcoded transform).

### Goals
- Decouple *where a secret is stored* from *how it is protected* (encryption is orthogonal).
- Support `keyvault | file | env` backends behind one interface, selectable per profile.
- Add an optional pepper that meaningfully requires two separate locations to decrypt.
- Preserve backward compatibility: existing KV + no-pepper setups keep working untouched.

### Non-goals
- Rotation/backup tooling for the local file store (the user owns local backups; noted in README).
- Pepper support for the `mock` backend (test-only) or `yubikey` backend (not built yet).
- Any change to the `logins/*.py` adapters — they keep receiving an already-decrypted value.
- Headless/Session-0 gesture support (the Hello dialog needs an interactive foreground desktop).

## 2. Background — current secret-resolution path

- `profiles.py` — non-secret config. `Profile.sp_secret` / `devops_pat_secret` hold the
  **names** of secrets; `canonical_secret_names()` derives `entra-login-<profile>-sp` etc.
  `Profile.vault_for(bootstrap)` resolves the per-profile vault with a `[bootstrap] vault`
  fallback (the precedent this design mirrors).
- `vault.py` — `get_secret(vault_url, cfg, name)` / `secret_exists(...)` / `set_secret(...)`
  read/write Key Vault, authenticated by the bootstrap SP.
- `crypto.py` — `encrypt()` / `decrypt_if_needed()` (`whc1:` blobs); `session()` derives one
  gesture for a whole `login`. Backend chosen by `[bootstrap] encryption`.
- `unlock/unlockers.py` — `Unlocker` ABC owns AES-256-GCM framing; `HelloUnlocker` derives
  the key from a TPM-resident Hello signature; `_derive_key(salt, params)` is the per-backend hook.
- `server.py:37` `_secret_for(profile, cfg, kind)` = `crypto.decrypt_if_needed(vault.get_secret(...))`
  — **the single read call site**. Presence checks at `server.py:247` and `:363` use
  `vault.secret_exists(...)`. The `logins/*.py` adapters receive the decrypted value.
- `bootstrap.py` — secret-zero (the SP secret that unlocks Key Vault); already supports
  **env var OR OS keychain** and already decrypts `whc1:` blobs. The pattern this design mirrors.

## 3. Design

### 3.1 `SecretStore` abstraction (`entra_login/secret_store.py`, new)

Mirrors the proven `Unlocker` strategy + factory pattern. A store is constructed from the
profile (+ bootstrap cfg), so it resolves a `kind` to its own locator internally.

```python
class SecretStore(ABC):
    def get(self, kind: str) -> str: ...      # "sp" | "devops-pat"; raises SecretStoreError if missing
    def exists(self, kind: str) -> bool: ...
    def set(self, kind: str, value: str) -> None: ...
    def describe(self) -> str: ...            # human label for messages/status

def get_store(profile: Profile, cfg: BootstrapConfig) -> SecretStore: ...
```

`kind` is normalized to a canonical token (accept both `devops-pat` and `devops_pat`,
matching the existing mixed usage in `server.py`) before mapping to the profile field.

Backends:
- **`KeyVaultStore`** — locator = `profile.sp_secret` / `devops_pat_secret` (the KV secret
  name). Thin wrapper over the existing `vault.py`; re-raises `VaultError` as `SecretStoreError`.
- **`FileStore`** — `~/.entra-login/secrets.ini`, a `[secrets]` section keyed by the canonical
  secret name, value = `whc1:` blob (or plaintext during migration). Path overridable via env
  (`ENTRA_LOGIN_SECRETS_FILE`). On POSIX, file mode `0o600`; on Windows, relies on
  user-profile ACLs (contents are ciphertext regardless).
- **`EnvStore`** — locator = `profile.sp_secret_env` / `devops_pat_secret_env` (explicit env
  var names); reads `os.environ`. `set()` raises `SecretStoreError` ("env store is read-only
  from the server; set the variable yourself") — see §3.4.

Selection: `get_store` resolves backend = `profile.store or cfg.secret_store or "keyvault"`.
Default `keyvault` preserves current behavior when nothing is configured.

### 3.2 Config schema (`entra_login/profiles.py`)

`BootstrapConfig` gains:
- `secret_store: str = ""` — global default backend (`keyvault | file | env`).
- `second_factor: str = ""` — `none | keychain` (whether new Hello encryptions fold the pepper).

`Profile` gains:
- `store: str = ""` — per-profile backend override.
- `sp_secret_env: str = ""`, `devops_pat_secret_env: str = ""` — env var names for the env store.
- `store_for(bootstrap) -> str` resolver (mirrors `vault_for`): `self.store or bootstrap.secret_store or "keyvault"`.

Example INI:
```ini
[bootstrap]
secret_store = file          # global default
second_factor = keychain     # fold pepper into new hello blobs

[beem-dev]
services = azure, devops
store = env                  # override
sp_secret_env = BEEM_DEV_SP_BLOB
devops_pat_secret_env = BEEM_DEV_PAT_BLOB

[beem-prod]
store = keyvault             # stays in KV
```

### 3.3 Pepper (`entra_login/pepper.py` new, `unlock/unlockers.py` changed)

- `pepper.py`: `get_or_create() -> bytes` (32 `os.urandom` bytes, base64 in keychain service
  `entra-login-pepper`, username `pepper`); `get() -> bytes | None`; `exists() -> bool`. Uses
  `keyring` (same dependency as secret-zero).
- `HelloUnlocker(use_pepper: bool = False)`: when enabled, key-derivation IKM becomes
  `tpm_signature + pepper`; `key = HKDF(IKM, salt, info)`. The pepper is fetched once and may
  be cached for the `crypto.session()` like the signature.
- **Self-describing blobs via the params flag.** `HelloUnlocker._new_params()` returns `b"\x01"`
  when a pepper is used, `b""` otherwise. The params bytes are already bound as AES-GCM AAD. On
  decrypt, `_derive_key(salt, params)` inspects the flag:
  - flag set → fold the pepper; if the keychain pepper is missing, raise a **clear** error
    (`"this blob requires the second-factor pepper, but none was found in the keychain"`),
    not a generic AEAD auth failure.
  - flag unset → derive without the pepper.
- Effects: old/no-pepper blobs still decrypt; new pepper blobs require the pepper; mixed state
  is supported during migration. `second_factor` config governs only *new* encryptions
  (via `crypto._instance` passing `use_pepper` when it constructs `HelloUnlocker`). The
  determinism baseline (a hash of the raw signature) is unaffected by the pepper.

### 3.4 Data flow

- **login**: `_secret_for(profile, cfg, kind)` → `get_store(profile, cfg).get(kind)` →
  `crypto.decrypt_if_needed(blob)` → login adapter. The login flow MUST wrap all secret
  resolution for a single `login` in `crypto.session()` so it prompts exactly one gesture
  (implementation verifies/adds this at the `server.py` login call site).
- **set-secret.py**: `blob = crypto.encrypt(value)` (gesture if hello+enabled) →
  - file / keyvault store: `store.set(kind, blob)`.
  - env store: cannot persist an env var from Python, so print the blob plus the exact
    PowerShell `$env:NAME = "..."` (session) and `setx NAME "..."` (persistent) lines for the
    user to run — same UX as `set-bootstrap-sp.py --env`.
- **status / verify**: presence checks call `store.exists(kind)` instead of `vault.secret_exists`.

### 3.5 Error handling

- New `SecretStoreError(RuntimeError)`. `get_store` raises on an unknown backend string.
  `FileStore`/`EnvStore` raise with the missing path / variable name named explicitly.
  `KeyVaultStore` converts `VaultError` → `SecretStoreError`.
- `server.py` broadens its `except vault.VaultError` to also catch `SecretStoreError`.
- Pepper-missing on a pepper-flagged blob → the clear error in §3.3. Determinism tripwire unchanged.

## 4. Testing

- **Unit (no hardware/CI):**
  - `FileStore` roundtrip against a `tmp_path` secrets.ini; missing key/file → `SecretStoreError`.
  - `EnvStore` read via monkeypatched env; `set()` raises; missing var names the expected variable.
  - `get_store` selection: per-profile override beats global default beats `keyvault` fallback.
  - Pepper: monkeypatch `hello_bridge.sign` (fixed bytes) and `pepper.get`/`get_or_create` to
    verify (a) `use_pepper` → params `b"\x01"`, (b) pepper roundtrip, (c) missing-pepper → clear
    error, (d) a no-flag (old) blob still decrypts with the pepper configured.
- **Manual (one gesture):** extend `scripts/hello-selftest.py` to also roundtrip with
  `second_factor=keychain` enabled, confirming the real keychain pepper path.

## 5. Migration / compatibility

- Defaults unchanged: unset `secret_store` → `keyvault`; unset `second_factor` → no pepper.
  Existing KV + no-pepper deployments behave exactly as today.
- Adopt local: set `[bootstrap] secret_store = file` (or per-profile `store`), then run
  `set-secret.py` to write `secrets.ini` (or set env vars for the env store).
- Adopt pepper: set `[bootstrap] second_factor = keychain`; the pepper auto-creates on first
  use; new blobs self-describe via the params flag, so old blobs keep decrypting.
- No real production blobs exist yet (the real-secret Key Vault path was never run), so enabling
  the pepper now costs nothing.

## 6. Security considerations

- The pepper is a **real second factor** only because it lives in a *different store* (OS
  keychain) than the ciphertext (file / env). Exfiltrating the file or environment does not
  yield the pepper; the keychain entry is DPAPI-bound to the Windows logon and is not a copyable file.
- A `whc1:` blob remains TPM- and gesture-gated; the storage medium is no longer the
  confidentiality boundary. Env vars are the leakier medium (process inheritance, logs), so the
  file store is preferred where a choice exists — though both hold only ciphertext.
- Dropping Key Vault for a profile also removes the need for the bootstrap SP / secret-zero for
  that profile. The trade-off given up: central access-audit logging, managed recovery, and
  cross-machine portability (TPM-binding already makes blobs machine-bound).
- "At rest only" still holds: code running in the live signed-in session can still prompt a
  gesture and read plaintext at point of use. No recovery if the TPM/Hello key resets (until the
  YubiKey backend adds a second enrolled key).

## 7. Resolved decisions

- Backend selection: per-profile `store` with `[bootstrap] secret_store` global default.
- File store: dedicated `~/.entra-login/secrets.ini` (`[secrets]` section), path overridable.
- Env store: explicit `sp_secret_env` / `devops_pat_secret_env` per profile.
- Pepper home: OS keychain (`entra-login-pepper`), 32 random bytes.
- Pepper opt-in via `[bootstrap] second_factor`, self-described per blob by a params flag.
- Abstraction shape: `SecretStore` ABC + factory (Approach A), not a branching resolver.
