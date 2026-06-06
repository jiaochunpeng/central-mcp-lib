"""Azure CLI sign-in: service principal (default), device code, or interactive,
then set the active subscription. Reports the signed-in account (no secrets)."""
from __future__ import annotations

import os
import tempfile

from ..profiles import Profile
from ..shell import CmdResult, run

_COMMON = ["--only-show-errors", "-o", "none"]


def _sp_login(profile: Profile, sp_secret: str) -> CmdResult:
    head = ["az", "login", "--service-principal", "-u", profile.client_id]
    tail = ["--tenant", profile.tenant_id, *_COMMON]
    # Primary: pass the secret via a 0600 temp file (az reads "@path"), so it
    # never appears in the process argument list.
    fd, path = tempfile.mkstemp(prefix="entra-login-", suffix=".txt")
    try:
        os.write(fd, sp_secret.encode("utf-8"))
        os.close(fd)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        res = run([*head, "-p", f"@{path}", *tail], redact=[sp_secret])
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    if res.ok:
        return res
    # Fallback: environments that don't expand "@file" for -p — retry inline (redacted).
    return run([*head, "-p", sp_secret, *tail], redact=[sp_secret])


def login(profile: Profile, sp_secret: str | None) -> dict:
    steps: list[dict] = []
    method = profile.auth_method or "service-principal"

    if method == "service-principal":
        if not (profile.client_id and profile.tenant_id and sp_secret):
            return {
                "ok": False,
                "error": "service-principal needs client_id, tenant_id, and an sp_secret stored in the vault.",
            }
        res = _sp_login(profile, sp_secret)
    elif method == "device-code":
        res = run(["az", "login", "--use-device-code", "--tenant", profile.tenant_id, *_COMMON], timeout=300)
    else:  # interactive
        res = run(["az", "login", "--tenant", profile.tenant_id, *_COMMON], timeout=300)

    steps.append({"step": "az login", "ok": res.ok, "detail": "ok" if res.ok else res.message()})
    if not res.ok:
        return {"ok": False, "steps": steps}

    if profile.subscription:
        sub = run(["az", "account", "set", "--subscription", profile.subscription, "--only-show-errors"])
        steps.append(
            {"step": "az account set", "ok": sub.ok, "detail": profile.subscription if sub.ok else sub.message()}
        )

    who = run(
        ["az", "account", "show", "--only-show-errors",
         "--query", "{name:name,id:id,tenant:tenantId,user:user.name}", "-o", "json"]
    )
    return {
        "ok": all(s["ok"] for s in steps),
        "steps": steps,
        "account": who.stdout.strip() if who.ok else None,
    }
