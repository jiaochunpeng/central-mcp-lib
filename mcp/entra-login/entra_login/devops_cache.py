"""Short-TTL, DPAPI-sealed cache for the decrypted Azure DevOps PAT.

Lets git/bash ops within the window reuse the PAT without another Windows Hello gesture —
the gesture gates only the *refresh*. The cached value is sealed with Windows DPAPI
(CryptProtectData): tied to the logged-in user, useless if copied to another account or
machine, and the expiry is sealed inside the blob so it can't be extended by editing a file.

SECURITY TRADE-OFF (accepted): while cached, a process running as you can DPAPI-unseal it
without a gesture. Keep the TTL short. Default 900 s; override with $ENTRA_DEVOPS_PAT_TTL.
"""
from __future__ import annotations

import base64
import ctypes
import json
import os
import time
from ctypes import wintypes
from pathlib import Path

_CACHE = Path.home() / ".entra-login" / ".devops-pat-cache.bin"


def _ttl() -> int:
    try:
        return int(os.environ.get("ENTRA_DEVOPS_PAT_TTL", "900"))
    except ValueError:
        return 900


class _BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _to_blob(b: bytes) -> _BLOB:
    buf = ctypes.create_string_buffer(b, len(b))
    return _BLOB(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))


def _dpapi(fn, data: bytes) -> bytes:
    inb, outb = _to_blob(data), _BLOB()
    if not fn(ctypes.byref(inb), None, None, None, None, 0, ctypes.byref(outb)):
        raise OSError("DPAPI call failed")
    try:
        return ctypes.string_at(outb.pbData, outb.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(outb.pbData)


def _protect(b: bytes) -> bytes:
    return _dpapi(ctypes.windll.crypt32.CryptProtectData, b)


def _unprotect(b: bytes) -> bytes:
    return _dpapi(ctypes.windll.crypt32.CryptUnprotectData, b)


def get() -> str | None:
    """The cached PAT if present and unexpired, else None (and the cache is cleared)."""
    try:
        raw = base64.b64decode(_CACHE.read_bytes())
        payload = json.loads(_unprotect(raw).decode("utf-8"))
        if time.time() < float(payload["expires_at"]):
            return payload["pat"]
    except Exception:
        pass
    clear()
    return None


def put(pat: str, ttl: int | None = None) -> None:
    payload = json.dumps({"pat": pat, "expires_at": time.time() + (ttl or _ttl())}).encode("utf-8")
    _CACHE.parent.mkdir(parents=True, exist_ok=True)
    _CACHE.write_bytes(base64.b64encode(_protect(payload)))
    if os.name != "nt":
        try:
            os.chmod(_CACHE, 0o600)
        except OSError:
            pass


def clear() -> None:
    try:
        _CACHE.unlink()
    except OSError:
        pass
