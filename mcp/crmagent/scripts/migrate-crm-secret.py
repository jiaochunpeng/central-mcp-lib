"""Move profile client_secret(s) out of crm-profiles.ini into the OS keychain (DPAPI), and
blank them in the ini. crmagent then reads the secret from the keychain at startup
(headless-safe, no prompt). The secret value is handled only inside this script — it is
never printed, logged, or returned to a model. No fingerprint needed (keychain write is silent).

Run it yourself (prefix ``!`` in Claude Code):

    uv run --directory C:/Users/jjiao/.agents/mcp/crmagent python scripts/migrate-crm-secret.py [profile ...]

With no arguments it migrates every profile that has a non-empty client_secret in the ini.
"""
import configparser
import os
import sys

import keyring

LIB = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INI = os.path.abspath(os.environ.get("CRM_PROFILES_FILE", os.path.join(LIB, "crm-profiles.ini")))
SERVICE = "crmagent"


def main(argv: list[str]) -> int:
    if not os.path.exists(INI):
        print(f"No profiles file at {INI}.")
        return 1
    cfg = configparser.ConfigParser()
    cfg.read(INI)
    targets = argv or list(cfg.sections())

    moved = []
    for name in targets:
        if name not in cfg:
            print(f"  skip '{name}': no such profile")
            continue
        val = cfg[name].get("client_secret", "")
        if not val:
            print(f"  skip '{name}': no client_secret in ini (already externalized?)")
            continue
        keyring.set_password(SERVICE, name, val)   # DPAPI-encrypted, per logged-in user
        cfg[name]["client_secret"] = ""             # blank it in the ini
        moved.append(name)

    if not moved:
        print("Nothing to migrate.")
        return 0

    with open(INI, "w") as f:
        cfg.write(f)
    print(f"Moved client_secret -> keychain (service '{SERVICE}') for: {', '.join(moved)}")
    print(f"Blanked client_secret in {INI}.")
    print("Restart crmagent; it now reads the secret from the keychain. The value was never printed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
