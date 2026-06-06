"""entra-login MCP server.

Global sign-in profile manager for Azure, Azure DevOps, Microsoft Fabric, and
Power Platform. Profile metadata lives in ``entra-profiles.ini`` (no secrets);
per-profile secrets live in Azure Key Vault (referenced by name); the bootstrap
SP secret lives in the OS keychain. **No secret value is ever returned to the
caller** — login adapters fetch secrets internally and report status only.
"""
from __future__ import annotations

from pathlib import Path

from mcp.server.fastmcp import FastMCP

from . import bootstrap, crypto, profiles, secret_store, vault
from .logins import azure as az_login
from .logins import devops as devops_login
from .logins import fabric as fabric_login
from .logins import powerplatform as pp_login
from .shell import cli_available, run

mcp = FastMCP("entra-login")

SERVICES = ("azure", "devops", "fabric", "powerplatform")
SERVER_DIR = str(Path(__file__).resolve().parent.parent).replace("\\", "/")

# Maps a profile's secret-name attribute to the CLI --kind token used by set-secret.py.
_KIND_FOR_ATTR = {"sp_secret": "sp", "devops_pat_secret": "devops-pat"}


def _secret_for(profile: profiles.Profile, cfg: profiles.BootstrapConfig, kind: str) -> str | None:
    """Fetch a profile secret from its configured store (keyvault/file/env), then decrypt
    if it is a whc1: blob (gesture). kind in {sp, devops_pat}. None if not configured."""
    store = secret_store.get_store(profile, cfg)
    if not store.configured(kind):
        return None
    return crypto.decrypt_if_needed(store.get(kind))


@mcp.tool()
def list_profiles() -> dict:
    """List all sign-in profiles with non-secret metadata and current CLI status.

    Call this FIRST whenever the user wants to log in to Azure / DevOps / Fabric /
    Power Apps, or before running any ``az`` / ``az devops`` / ``pac`` / ``fab``
    command. Present the choices, let the user pick, then call ``login(profile)``.
    Reveals only the NAMES of secrets expected in Key Vault, never their values.
    """
    cfg = profiles.load_bootstrap()
    profs = profiles.load_profiles()
    return {
        "bootstrap_configured": cfg.configured,
        "bootstrap_secret_present": bootstrap.has_bootstrap_secret(),
        "bootstrap_secret_source": bootstrap.bootstrap_secret_source(),  # env | keychain | None
        "encryption_backend": cfg.encryption or "none",  # client-side encryption of secret values
        "secret_store_default": cfg.secret_store or "keyvault",
        "second_factor": cfg.second_factor or "none",
        "default_vault": cfg.vault,
        "profiles": [p.public_dict() for p in profs.values()],
        "cli_available": {c: cli_available(c) for c in ("az", "pac", "fab")},
    }


@mcp.tool()
def login(profile: str, services: list[str] | None = None) -> dict:
    """Sign in for a profile: fetch its secrets from Key Vault and authenticate
    the relevant CLIs (az / az devops / fab / pac).

    ``services`` optionally restricts which surfaces to log into (subset of
    azure, devops, fabric, powerplatform); default = the profile's configured
    services. Returns per-service status. No secret values are returned.
    """
    cfg = profiles.load_bootstrap()
    p = profiles.get_profile(profile)
    if p is None:
        return {"ok": False, "error": f"No profile named '{profile}'. Call list_profiles()."}

    targets = [s for s in (services or p.services) if s in SERVICES]
    if not targets:
        return {"ok": False, "error": f"No valid services to log into. Profile services: {p.services}"}

    # Fetch every secret we need up front (single vault session) BEFORE any
    # `az login` overwrites the CLI context the vault read might depend on.
    need_sp = (
        "fabric" in targets
        or "powerplatform" in targets
        or ("azure" in targets and (p.auth_method or "service-principal") == "service-principal")
    )
    # One gesture covers secret-zero decryption + all this profile's secrets.
    try:
        with crypto.session():
            sp_secret = _secret_for(p, cfg, "sp") if need_sp else None
            pat = _secret_for(p, cfg, "devops_pat") if "devops" in targets else None
    except (vault.VaultError, secret_store.SecretStoreError) as e:
        return {"ok": False, "error": str(e)}
    except RuntimeError as e:  # Hello/decryption failure or determinism tripwire
        return {"ok": False, "error": f"decryption failed: {e}"}

    results: dict[str, dict] = {}
    if "azure" in targets:
        results["azure"] = az_login.login(p, sp_secret)
    if "devops" in targets:
        results["devops"] = devops_login.login(p, pat)
    if "fabric" in targets:
        results["fabric"] = fabric_login.login(p, sp_secret)
    if "powerplatform" in targets:
        results["powerplatform"] = pp_login.login(p, sp_secret)

    return {
        "ok": all(r.get("ok") for r in results.values()),
        "profile": profile,
        "services": targets,
        "results": results,
    }


@mcp.tool()
def status() -> dict:
    """Show current sign-in state across az, az devops, pac, and fab (no secrets)."""
    out: dict = {}
    if cli_available("az"):
        acc = run(
            ["az", "account", "show", "--only-show-errors",
             "--query", "{name:name,id:id,tenant:tenantId,user:user.name}", "-o", "json"]
        )
        out["azure"] = acc.stdout.strip() if acc.ok else "not signed in"
        dev = run(["az", "devops", "configure", "--list", "--only-show-errors"])
        if dev.ok and dev.stdout.strip():
            out["devops"] = dev.stdout.strip()
    if cli_available("pac"):
        pa = run(["pac", "auth", "list"])
        out["powerplatform"] = pa.stdout.strip() if pa.ok else "not signed in"
    if cli_available("fab"):
        fb = run(["fab", "auth", "status"])
        out["fabric"] = fb.stdout.strip() if fb.ok else "not signed in"
    return out


@mcp.tool()
def logout(scope: str = "all") -> dict:
    """Sign out. scope='all' (default) clears az, pac, and fab sessions."""
    out: dict = {}
    if cli_available("az"):
        out["azure"] = run(["az", "logout", "--only-show-errors"]).ok
    if cli_available("pac"):
        out["powerplatform"] = run(["pac", "auth", "clear"]).ok
    if cli_available("fab"):
        out["fabric"] = run(["fab", "auth", "logout"]).ok
    return out


@mcp.tool()
def add_profile(
    name: str,
    services: list[str],
    tenant_id: str,
    client_id: str,
    subscription: str = "",
    key_vault: str = "",
    sp_secret: str = "",
    devops_org: str = "",
    devops_pat_secret: str = "",
    powerplatform_url: str = "",
    username: str = "",
    auth_method: str = "service-principal",
) -> dict:
    """Create or overwrite a sign-in profile (non-secret metadata only).

    ``sp_secret`` and ``devops_pat_secret`` are the NAMES of secrets in Key Vault,
    not the secret values. Store the actual values with scripts/set-secret.py.
    """
    p = profiles.Profile(
        name=name,
        services=[s.strip().lower() for s in services],
        auth_method=auth_method,
        tenant_id=tenant_id,
        client_id=client_id,
        subscription=subscription,
        key_vault=key_vault,
        sp_secret=sp_secret,
        devops_org=devops_org,
        devops_pat_secret=devops_pat_secret,
        powerplatform_url=powerplatform_url,
        username=username,
    )
    profiles.save_profile(p)
    return {"ok": True, "profile": p.public_dict()}


@mcp.tool()
def update_profile(
    name: str,
    services: list[str] | None = None,
    tenant_id: str | None = None,
    client_id: str | None = None,
    subscription: str | None = None,
    key_vault: str | None = None,
    sp_secret: str | None = None,
    devops_org: str | None = None,
    devops_pat_secret: str | None = None,
    powerplatform_url: str | None = None,
    username: str | None = None,
    auth_method: str | None = None,
) -> dict:
    """Update selected fields of an existing profile. Only provided (non-null)
    fields change. Secret fields take Key Vault secret NAMES, not values."""
    p = profiles.get_profile(name)
    if p is None:
        return {"ok": False, "error": f"No profile named '{name}'."}
    if services is not None:
        p.services = [s.strip().lower() for s in services]
    for attr, val in (
        ("tenant_id", tenant_id),
        ("client_id", client_id),
        ("subscription", subscription),
        ("key_vault", key_vault),
        ("sp_secret", sp_secret),
        ("devops_org", devops_org),
        ("devops_pat_secret", devops_pat_secret),
        ("powerplatform_url", powerplatform_url),
        ("username", username),
        ("auth_method", auth_method),
    ):
        if val is not None:
            setattr(p, attr, val)
    profiles.save_profile(p)
    return {"ok": True, "profile": p.public_dict()}


@mcp.tool()
def remove_profile(name: str) -> dict:
    """Delete a profile's metadata from the INI. Does NOT delete vault secrets."""
    ok = profiles.remove_profile(name)
    return {"ok": ok, "removed": name if ok else None}


@mcp.tool()
def verify_vault_secret(profile: str, kind: str = "sp") -> dict:
    """Check that a profile's secret exists in Key Vault. kind in {sp, devops_pat}.
    Returns presence only — never the secret value."""
    cfg = profiles.load_bootstrap()
    p = profiles.get_profile(profile)
    if p is None:
        return {"ok": False, "error": f"No profile named '{profile}'."}
    store = secret_store.get_store(p, cfg)
    if not store.configured(kind):
        return {"ok": False, "error": f"Profile has no '{kind}' secret configured."}
    try:
        present = store.exists(kind)
    except secret_store.SecretStoreError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "kind": kind, "store": store.describe(), "present": present}


_HOLDS = {
    "sp_secret": "the service-principal client secret (used for az / fabric / power platform)",
    "devops_pat_secret": "the Azure DevOps personal access token (PAT)",
}
_ATTR_FOR_KIND = {kind: attr for attr, kind in _KIND_FOR_ATTR.items()}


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


def _secret_steps(p: profiles.Profile, store_label: str) -> list[dict]:
    """One seeding command per secret the profile references."""
    return [_step_for(p, attr, store_label) for attr in _KIND_FOR_ATTR if getattr(p, attr)]


@mcp.tool()
def setup_profile(
    name: str,
    services: list[str],
    tenant_id: str,
    client_id: str,
    subscription: str = "",
    key_vault: str = "",
    devops_org: str = "",
    powerplatform_url: str = "",
    username: str = "",
    auth_method: str = "service-principal",
) -> dict:
    """Start a new profile: save its (non-secret) metadata with auto-derived Key
    Vault secret NAMES, then return the exact commands to seed each secret value.

    Use this to onboard a profile. The secret names follow
    ``entra-login-<name>-sp`` / ``entra-login-<name>-devops-pat``. After this,
    have the user run each returned command (prefixed with ``!`` so the secret is
    typed into a hidden prompt and written straight to Key Vault — never to chat),
    then call ``profile_readiness(name)`` and finally ``login(name)``.
    """
    services = [s.strip().lower() for s in services]
    cfg = profiles.load_bootstrap()
    names = profiles.canonical_secret_names(name, services, auth_method)
    p = profiles.Profile(
        name=name,
        services=services,
        auth_method=auth_method,
        tenant_id=tenant_id,
        client_id=client_id,
        subscription=subscription,
        key_vault=key_vault,
        sp_secret=names.get("sp_secret", ""),
        devops_org=devops_org,
        devops_pat_secret=names.get("devops_pat_secret", ""),
        powerplatform_url=powerplatform_url,
        username=username,
    )
    profiles.save_profile(p)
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


@mcp.tool()
def profile_readiness(name: str) -> dict:
    """Report which of a profile's Key Vault secrets exist vs. are missing, with
    the commands to create the missing ones. Run before login(). No values returned."""
    cfg = profiles.load_bootstrap()
    p = profiles.get_profile(name)
    if p is None:
        return {"ok": False, "error": f"No profile named '{name}'. Use setup_profile()."}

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


if __name__ == "__main__":
    mcp.run()
