"""Power Platform CLI (``pac``) auth via service principal.

Flags are confirmed against ``pac auth create --help`` at build time; see SERVER.md.
"""
from __future__ import annotations

from ..profiles import Profile
from ..shell import cli_available, run

INSTALL_HINT = "pac CLI not installed. Install with: dotnet tool install --global Microsoft.PowerApps.CLI.Tool"


def login(profile: Profile, sp_secret: str | None) -> dict:
    if not cli_available("pac"):
        return {"ok": False, "error": INSTALL_HINT}
    if not (profile.client_id and profile.tenant_id and sp_secret):
        return {"ok": False, "error": "Power Platform SP auth needs client_id, tenant_id, and an sp_secret in the vault."}

    cmd = ["pac", "auth", "create",
           "--applicationId", profile.client_id,
           "--clientSecret", sp_secret,
           "--tenant", profile.tenant_id]
    if profile.powerplatform_url:
        cmd += ["--environment", profile.powerplatform_url]

    res = run(cmd, redact=[sp_secret])
    return {"ok": res.ok, "detail": "ok" if res.ok else res.message()}
