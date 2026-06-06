"""No-secret self-test for the Hello/TPM client-side encryption backend.

Roundtrips a *throwaway* value through ``entra_login.crypto`` with the ``hello``
backend, inside a single ``crypto.session()`` so it needs only ONE fingerprint scan.
Stores/uses NO real secret and touches NO Key Vault — it just proves the ported
Windows Hello bridge works in this (production) copy of the server.

Run it in a FOREGROUND terminal you can see — the Windows Hello consent dialog must
be the focused window or it silently never accepts the scan and the call hangs until
the 120s timeout (``HelloError: Hello prompt timed out``):

    uv run --directory C:/Users/jjiao/.agents/mcp/entra-login python scripts/hello-selftest.py
"""
import os
import tempfile
from pathlib import Path

# Point the config loader at a throwaway INI that selects the hello backend.
# (encrypt() only reads [bootstrap] encryption — no real tenant/client/vault needed.)
_ini = Path(tempfile.gettempdir()) / "entra-login-hello-selftest.ini"
import sys
_with_pepper = "--pepper" in sys.argv
_cfg = "[bootstrap]\nencryption=hello\n" + ("second_factor=keychain\n" if _with_pepper else "")
_ini.write_text(_cfg, encoding="utf-8")
os.environ["ENTRA_PROFILES_FILE"] = str(_ini)

from entra_login import crypto  # noqa: E402  (after env var is set)

SAMPLE = "throwaway-not-a-real-secret"


def main() -> int:
    print("configured backend:", crypto.configured_backend(),
          "| second factor:", "on" if crypto.second_factor_enabled() else "off")
    if not crypto.enabled():
        print("FAILED: hello backend not enabled")
        return 1

    print("Scan your fingerprint ONCE when the Windows Hello dialog appears...")
    with crypto.session():  # sign once, reuse for encrypt + decrypt
        blob = crypto.encrypt(SAMPLE)
        recovered = crypto.decrypt_if_needed(blob)

    print("blob marker :", blob[:11], "...")  # 'whc1:hello:' — never the plaintext
    ok = recovered == SAMPLE
    print("roundtrip   :", "OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
