"""Set the BOOTSTRAP service-principal client secret (the 'secret-zero' that
unlocks Key Vault).

By default it goes into the **OS keychain** (Windows Credential Manager, DPAPI-
encrypted). Pass ``--env`` to store it in the ``ENTRA_LOGIN_BOOTSTRAP_SECRET``
user environment variable instead (plaintext in the registry — not recommended).

Run this yourself so the secret never enters the chat / model context. In Claude
Code, prefix with ``!`` to run it in your terminal:

    ! uv run --directory C:/Users/jjiao/.agents/mcp/entra-login python scripts/set-bootstrap-sp.py

You'll be prompted (hidden) for the secret. The non-secret bootstrap tenant_id /
client_id go in entra-profiles.ini under [bootstrap]. After storing, restart
Claude Code so the MCP server picks it up (a new terminal too, if you used --env).
"""
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from entra_login import bootstrap  # noqa: E402


def _set_user_env_var_windows(name: str, value: str) -> None:
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)


def main(argv: list[str]) -> int:
    use_env = "--env" in argv
    target = f"env var {bootstrap.ENV_VAR} (plaintext)" if use_env else "OS keychain (Credential Manager, DPAPI)"
    print(f"Storing the entra-login BOOTSTRAP service-principal secret in: {target}")
    print("(This is the only secret kept locally; everything else lives in Key Vault.)\n")

    secret = getpass.getpass("Bootstrap SP client secret: ").strip()
    if not secret:
        print("No value entered; aborting.")
        return 1
    if secret != getpass.getpass("Re-enter to confirm: ").strip():
        print("Values did not match; aborting.")
        return 1

    # Optionally fingerprint-encrypt secret-zero itself. Trade-off: every Key Vault
    # operation then needs a Hello gesture (to decrypt secret-zero to reach the vault).
    to_store = secret
    if "--encrypt" in argv:
        from entra_login import crypto

        if not crypto.enabled():
            print("--encrypt needs [bootstrap] encryption=hello in entra-profiles.ini first; aborting.")
            return 1
        print("\nFingerprint-encrypting secret-zero (scan when prompted)...")
        to_store = crypto.encrypt(secret)

    if not use_env:
        bootstrap.set_bootstrap_secret_keychain(to_store)
        print(f"\nStored (DPAPI-encrypted) in the OS keychain ('{bootstrap.SERVICE}' / '{bootstrap.USERNAME}').")
        print("Restart Claude Code so the MCP server picks it up.")
        print("Verify with the list_profiles tool -> bootstrap_secret_source: 'keychain'.")
        return 0

    if os.name == "nt":
        _set_user_env_var_windows(bootstrap.ENV_VAR, to_store)
        os.environ[bootstrap.ENV_VAR] = to_store  # current process, for any immediate check
        print(f"\nSet user environment variable {bootstrap.ENV_VAR}.")
        print("Open a NEW terminal and restart Claude Code so the MCP server inherits it.")
    else:
        print("\nAdd this to your shell profile, then restart Claude Code:")
        print(f"    export {bootstrap.ENV_VAR}='<the secret you just entered>'")
    print("Verify with the list_profiles tool -> bootstrap_secret_source: 'env'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
