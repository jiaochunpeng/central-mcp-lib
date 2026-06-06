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
