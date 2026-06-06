"""Microsoft Fabric CLI (``fab``) sign-in via service principal.

Flags are confirmed against ``fab auth login --help`` at build time; see SERVER.md.
"""
from __future__ import annotations

from ..profiles import Profile
from ..shell import cli_available, run

INSTALL_HINT = "fab CLI not installed. Install with: uv tool install ms-fabric-cli"


def login(profile: Profile, sp_secret: str | None) -> dict:
    if not cli_available("fab"):
        return {"ok": False, "error": INSTALL_HINT}
    if not (profile.client_id and profile.tenant_id and sp_secret):
        return {"ok": False, "error": "Fabric SP login needs client_id, tenant_id, and an sp_secret in the vault."}

    # fab has no --service-principal flag; SP auth is implied by -u/-p/--tenant.
    res = run(
        ["fab", "auth", "login",
         "-u", profile.client_id,
         "-p", sp_secret,
         "--tenant", profile.tenant_id],
        redact=[sp_secret],
    )
    return {"ok": res.ok, "detail": "ok" if res.ok else res.message()}
