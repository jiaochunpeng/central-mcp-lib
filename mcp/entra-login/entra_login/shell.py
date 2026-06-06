"""Run external CLIs safely on Windows/POSIX, with secret redaction on output.

On Windows, ``az`` resolves to ``az.cmd``; CreateProcess can't launch a .cmd
directly, so we resolve the full path and route .cmd/.bat through ``cmd /c``.
Secrets are passed via stdin or temp files where possible; any that must appear
in argv are redacted out of captured output via ``redact=``.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass


@dataclass
class CmdResult:
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    def message(self, limit: int = 800) -> str:
        text = (self.stderr or self.stdout or "").strip()
        return text[-limit:]


def _resolve(cmd: list[str]) -> list[str]:
    exe = shutil.which(cmd[0]) or cmd[0]
    args = [exe, *cmd[1:]]
    if os.name == "nt" and exe.lower().endswith((".cmd", ".bat")):
        return ["cmd", "/c", *args]
    return args


def _redact(text: str, secrets: list[str] | None) -> str:
    if not text or not secrets:
        return text
    for s in secrets:
        if s:
            text = text.replace(s, "***")
    return text


def run(
    cmd: list[str],
    *,
    stdin: str | None = None,
    env: dict | None = None,
    timeout: int = 180,
    redact: list[str] | None = None,
) -> CmdResult:
    proc_env = {**os.environ, **(env or {})} if env else None
    try:
        p = subprocess.run(
            _resolve(cmd),
            input=stdin,
            capture_output=True,
            text=True,
            env=proc_env,
            timeout=timeout,
            shell=False,
        )
        rc, out, err = p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return CmdResult(127, "", f"command not found: {cmd[0]}")
    except subprocess.TimeoutExpired:
        return CmdResult(124, "", f"timed out after {timeout}s: {cmd[0]}")
    return CmdResult(rc, _redact(out, redact), _redact(err, redact))


def cli_available(name: str) -> bool:
    return shutil.which(name) is not None
