"""Git credential helper: hand git the Azure DevOps PAT, decrypted on demand from an
encrypted env-var blob behind a Windows Hello gesture (+ pepper), with a short DPAPI-sealed
cache so it's one fingerprint per ~15 min rather than per git op.

Git feeds key=value attribute lines on stdin for an operation ("get"/"store"/"erase"). For
a "get" on https://dev.azure.com we return the cached PAT (no gesture) or decrypt the blob
in $BEEM_DEVOPS_PAT_BLOB (gesture) and cache it. The PAT only ever flows over git's pipe —
never to disk in plaintext, the terminal, or the model.

FAILS CLOSED: if no blob/cache is available we decline; the migration removes the GCM
plaintext fallback for this host, so a missing blob makes git prompt rather than silently
reuse a stored plaintext PAT. NOTE: the Hello dialog needs an interactive foreground
terminal — git invoked by an IDE / background job / service won't get a prompt.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from entra_login import crypto, devops_cache  # noqa: E402

ENV_VAR = "BEEM_DEVOPS_PAT_BLOB"
HOST = "dev.azure.com"
USERNAME = "pat"


def _read_attrs() -> dict[str, str]:
    attrs: dict[str, str] = {}
    for line in sys.stdin:
        line = line.rstrip("\r\n")
        if line == "":
            break
        if "=" in line:
            k, v = line.split("=", 1)
            attrs[k] = v
    return attrs


def _get_pat() -> str | None:
    """Cached PAT (no gesture) if warm; else decrypt the env blob (gesture) and cache it."""
    cached = devops_cache.get()
    if cached is not None:
        return cached
    blob = os.environ.get(ENV_VAR)
    if not blob:
        return None
    pat = crypto.decrypt_if_needed(blob)  # <-- Windows Hello gesture + pepper
    devops_cache.put(pat)
    return pat


def main(argv: list[str]) -> int:
    op = argv[0] if argv else ""
    if op != "get":
        return 0  # store / erase: no-op — we never persist plaintext via git
    attrs = _read_attrs()
    if attrs.get("protocol", "").lower() != "https" or attrs.get("host", "").lower() != HOST:
        return 0  # out of scope (only https://dev.azure.com) — stay silent so git moves on
    try:
        pat = _get_pat()
    except Exception as e:  # message only — never the secret
        sys.stderr.write(f"git-credential-winhello: could not get the PAT: {type(e).__name__}\n")
        return 1
    if not pat:
        return 0  # nothing configured — decline (no GCM fallback after migration => fails closed)
    out = sys.stdout
    out.write(f"username={USERNAME}\n")
    out.write(f"password={pat}\n")
    out.write("\n")
    out.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
