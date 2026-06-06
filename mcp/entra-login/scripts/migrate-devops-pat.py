"""Migrate the Azure DevOps PAT from Windows Credential Manager into the encrypted env-var
store, wire git to the gesture-gated helper (with a DPAPI TTL cache), and purge the old
plaintext GCM entries so git can't silently fall back to them.

Run it YOURSELF in a foreground terminal (prefix ``!`` in Claude Code). Default run:
  1. pull the PAT from Git Credential Manager (read internally; never printed),
  2. encrypt it (``[bootstrap] encryption = hello`` -> Hello gesture; ``second_factor =
     keychain`` folds the pepper),
  3. ``setx`` the ``whc1:`` ciphertext blob into the env var,
  4. wire the git credential helper for dev.azure.com (our helper ONLY — no GCM fallback,
     no broken ``cache`` helper; caching is done by the helper's DPAPI TTL cache).

Then verify ``git pull`` works in a NEW terminal, and finally purge the old GCM plaintext:
     ...python scripts/migrate-devops-pat.py --cleanup-gcm

Prereq: ``[bootstrap] encryption = hello`` in entra-profiles.ini (refuses to store plaintext).
"""
import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from entra_login import crypto  # noqa: E402

ENV_VAR = "BEEM_DEVOPS_PAT_BLOB"
HOST = "dev.azure.com"
SERVER_DIR = str(Path(__file__).resolve().parent.parent).replace("\\", "/")
HELPER = f"!uv run --directory {SERVER_DIR} python {SERVER_DIR}/scripts/git-credential-winhello.py"


def _pat_from_gcm() -> str | None:
    try:
        p = subprocess.run(
            ["git", "credential", "fill"],
            input=f"protocol=https\nhost={HOST}\n\n",
            capture_output=True, text=True, timeout=30,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if p.returncode != 0:
        return None
    for line in p.stdout.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1]
    return None


def _set_env_var(name: str, value: str) -> bool:
    return subprocess.run(["setx", name, value], capture_output=True, text=True).returncode == 0


def _wire_git() -> bool:
    """Make our helper the ONLY credential helper for dev.azure.com (empty-string reset drops
    GCM for this host; caching is internal to the helper, so no 'cache' helper is added)."""
    key = f"credential.https://{HOST}.helper"
    cmds = [
        ["git", "config", "--global", key, ""],            # reset inherited helpers (incl. GCM) for this host
        ["git", "config", "--global", "--add", key, HELPER],
    ]
    return all(subprocess.run(c, capture_output=True, text=True).returncode == 0 for c in cmds)


def _gcm_targets() -> list[str]:
    """Credential Manager targets for dev.azure.com git creds (names only, no values)."""
    p = subprocess.run(["cmdkey", "/list"], capture_output=True, text=True)
    targets = []
    for line in p.stdout.splitlines():
        s = line.strip()
        if s.lower().startswith("target:") and "dev.azure.com" in s.lower() and "git:" in s.lower():
            targets.append(s.split("target=", 1)[1] if "target=" in s else s.split(":", 1)[1].strip())
    return targets


def cleanup_gcm() -> int:
    targets = _gcm_targets()
    if not targets:
        print("No dev.azure.com git entries remain in Credential Manager.")
        return 0
    print("Deleting the old plaintext PAT entries from Credential Manager:")
    for t in targets:
        ok = subprocess.run(["cmdkey", f"/delete:{t}"], capture_output=True, text=True).returncode == 0
        print(f"  {'deleted ' if ok else 'FAILED  '} {t}")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env-var", default=ENV_VAR)
    ap.add_argument("--cleanup-gcm", action="store_true",
                    help="purge old dev.azure.com plaintext entries from Credential Manager (run after verifying)")
    args = ap.parse_args(argv)

    if args.cleanup_gcm:
        return cleanup_gcm()

    pat = _pat_from_gcm()
    if not pat:
        import getpass
        pat = getpass.getpass("PAT not found in Credential Manager. Paste the Azure DevOps PAT (hidden): ").strip()
    if not pat:
        print("No PAT available; aborting.")
        return 1

    blob = crypto.encrypt(pat)  # <-- Windows Hello gesture + pepper
    if not crypto.is_blob(blob):
        print("Encryption is NOT enabled, so the PAT would be stored in PLAINTEXT — aborting.\n"
              "Set [bootstrap] encryption = hello (and second_factor = keychain) in entra-profiles.ini, then re-run.")
        return 1

    if not _set_env_var(args.env_var, blob):
        print(f"Failed to set {args.env_var} via setx; aborting.")
        return 1
    print(f"[ok] encrypted PAT stored in env var {args.env_var} (ciphertext; visible in NEW terminals).")

    if _wire_git():
        print(f"[ok] git wired for {HOST}: our gesture-gated helper only (no GCM fallback, DPAPI ~15-min cache).")
    else:
        print("[warn] could not apply git config automatically — see docs/git-devops-pat.md.")

    print("\nNext:")
    print("  1) Open a NEW terminal, then: git pull   -> one fingerprint (then cached ~15 min).")
    print("  2) Once that works, purge the old plaintext PAT from Credential Manager:")
    print(f"       uv run --directory {SERVER_DIR} python scripts/migrate-devops-pat.py --cleanup-gcm")
    print("\nThe PAT was never printed; only the encrypted blob was stored.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
