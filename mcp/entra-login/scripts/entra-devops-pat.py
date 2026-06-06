"""Print the Azure DevOps PAT to stdout for bash/PowerShell command substitution:

    PAT="$(uv run --directory C:/Users/jjiao/.agents/mcp/entra-login python scripts/entra-devops-pat.py)"
    curl -u ":$PAT" https://dev.azure.com/...

Returns the cached PAT (no gesture) if the DPAPI cache is warm, else decrypts the blob in
$BEEM_DEVOPS_PAT_BLOB behind a Windows Hello gesture (+ pepper) and caches it. The PAT is
written ONLY to stdout (no trailing newline, so $(...) is exact) — never to disk in
plaintext or to the model.

WARNING: command substitution places the plaintext PAT into your shell/process environment
transiently. Use it at the point of need and let it go out of scope.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from entra_login import crypto, devops_cache  # noqa: E402

ENV_VAR = "BEEM_DEVOPS_PAT_BLOB"


def main() -> int:
    pat = devops_cache.get()
    if pat is None:
        blob = os.environ.get(ENV_VAR)
        if not blob:
            sys.stderr.write(f"{ENV_VAR} is not set — run scripts/migrate-devops-pat.py first.\n")
            return 1
        try:
            pat = crypto.decrypt_if_needed(blob)  # <-- Windows Hello gesture + pepper
        except Exception as e:  # message only — never the secret
            sys.stderr.write(f"entra-devops-pat: could not decrypt the PAT: {type(e).__name__}\n")
            return 1
        devops_cache.put(pat)
    sys.stdout.write(pat)  # no trailing newline
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
