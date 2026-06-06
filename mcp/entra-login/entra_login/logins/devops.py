"""Azure DevOps: set the default organization, then sign in with a PAT.

``az devops login`` reads the PAT from stdin, so the token never appears in argv.
"""
from __future__ import annotations

from ..profiles import Profile
from ..shell import run


def login(profile: Profile, pat: str | None) -> dict:
    if not profile.devops_org:
        return {"ok": False, "error": "devops_org not set for this profile."}

    steps: list[dict] = []
    cfg = run(
        ["az", "devops", "configure", "--defaults", f"organization={profile.devops_org}", "--only-show-errors"]
    )
    steps.append(
        {"step": "az devops configure", "ok": cfg.ok, "detail": profile.devops_org if cfg.ok else cfg.message()}
    )

    if not pat:
        return {
            "ok": False,
            "steps": steps,
            "error": "No PAT available — set devops_pat_secret to a Key Vault secret name and store the PAT there.",
        }

    li = run(["az", "devops", "login", "--organization", profile.devops_org], stdin=pat + "\n", redact=[pat])
    steps.append({"step": "az devops login", "ok": li.ok, "detail": "ok" if li.ok else li.message()})
    return {"ok": all(s["ok"] for s in steps), "steps": steps}
