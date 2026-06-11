"""Bridge to Windows Hello / TPM via a PowerShell + WinRT helper (hello_sign.ps1).

KeyCredentialManager calls run in the .ps1 (which triggers the fingerprint prompt);
we shell out and parse ``KEY=VALUE`` lines. Only a signature is ever returned.
"""
from __future__ import annotations

import base64
from pathlib import Path

from ..shell import run as _shell_run

_PS1 = Path(__file__).resolve().parent / "hello_sign.ps1"
DEFAULT_KEY = "entra-login-hello"


class HelloError(RuntimeError):
    pass


def _run(args: list[str], timeout: int = 120) -> dict[str, str]:
    # shell.run gives file-based capture (no blocking on grandchild-held pipe
    # handles, e.g. Add-Type's csc.exe), DEVNULL stdin (powershell can't read
    # the MCP server's JSON-RPC stream), and a tree kill on timeout.
    cmd = [
        "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
        "-File", str(_PS1), *args,
    ]
    res = _shell_run(cmd, timeout=timeout)
    if res.returncode == 127:
        raise HelloError("powershell.exe not found")
    if res.returncode == 124:
        raise HelloError(f"Hello prompt timed out after {timeout}s (no scan?)")

    out: dict[str, str] = {}
    for line in (res.stdout or "").splitlines():
        line = line.strip()
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    if "ERROR" in out:
        raise HelloError(out["ERROR"])
    if res.returncode != 0:
        raise HelloError((res.stderr or "").strip() or f"powershell exit {res.returncode}")
    return out


def is_supported() -> bool:
    return _run(["-CheckOnly"]).get("SUPPORTED", "").lower() == "true"


def enroll(key_name: str = DEFAULT_KEY) -> dict[str, str]:
    """Create the TPM-backed Hello key if missing (idempotent; never rotates).
    May include CREATED and ATTESTATION (TPM vs software fallback)."""
    return _run(["-KeyName", key_name, "-Create"])


def sign(challenge: bytes, key_name: str = DEFAULT_KEY) -> bytes:
    """Sign `challenge` with the TPM-resident Hello key (triggers fingerprint/PIN).
    Deterministic (RSA PKCS#1 v1.5 / SHA-256) on current Windows — verified at runtime
    by the caller's tripwire."""
    res = _run(["-KeyName", key_name, "-ChallengeB64", base64.b64encode(challenge).decode()])
    sig = res.get("SIGNATURE")
    if not sig:
        raise HelloError("no signature returned by Hello")
    return base64.b64decode(sig)
