"""Run external CLIs safely on Windows/POSIX, with secret redaction on output.

On Windows, ``az`` resolves to ``az.cmd``; CreateProcess can't launch a .cmd
directly, so we resolve the full path and route .cmd/.bat through ``cmd /c``.
Secrets are passed via stdin or temp files where possible; any that must appear
in argv are redacted out of captured output via ``redact=``.

Capture goes to temp FILES, not pipes. Pipe capture (``capture_output=True``)
blocks until EOF, which needs every inherited write handle closed — and ``az``
spawns a detached telemetry child that inherits them, so the parent kept
blocking long after ``az`` itself exited (the 2026-06-11 ``login`` hang). With
file capture we wait only for the direct child, then read the files; a
grandchild keeping its handle open costs nothing. Telemetry is also disabled at
the source via ``AZURE_CORE_COLLECT_TELEMETRY=0``. stdin defaults to DEVNULL so
no child can sit on — or worse, read from — the MCP server's JSON-RPC stdin;
when input is given it is fed from a daemon thread, so a child that exits
without reading (or never reads) can neither raise out of run() nor outlast
the timeout. On timeout the whole process tree is killed (``taskkill /T``),
never re-waited. Output transits disk briefly (auto-deleted temp files), so
never run a command that PRINTS a secret value through run() — pass secrets
via stdin/redact and keep vault reads in-process.
"""
from __future__ import annotations

import locale
import os
import shutil
import subprocess
import tempfile
import threading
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


def _feed_stdin(p: subprocess.Popen, data: bytes) -> None:
    try:
        p.stdin.write(data)
        p.stdin.close()
    except OSError:
        pass  # child exited without reading stdin; its rc tells the story


def _kill_tree(p: subprocess.Popen) -> None:
    """Kill the child and, on Windows, its descendants (taskkill /T). The POSIX
    branch kills only the direct child — grandchildren can't block us anyway
    with file-based capture."""
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(p.pid)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    else:
        p.kill()
    try:
        p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def run(
    cmd: list[str],
    *,
    stdin: str | None = None,
    env: dict | None = None,
    timeout: int = 180,
    redact: list[str] | None = None,
) -> CmdResult:
    proc_env = {**os.environ, "AZURE_CORE_COLLECT_TELEMETRY": "0", **(env or {})}
    enc = locale.getpreferredencoding(False)
    with tempfile.TemporaryFile() as out_f, tempfile.TemporaryFile() as err_f:
        try:
            p = subprocess.Popen(
                _resolve(cmd),
                stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                stdout=out_f,
                stderr=err_f,
                env=proc_env,
                shell=False,
            )
        except FileNotFoundError:
            return CmdResult(127, "", f"command not found: {cmd[0]}")

        timed_out = False
        feeder: threading.Thread | None = None
        try:
            if stdin is not None and p.stdin is not None:
                feeder = threading.Thread(target=_feed_stdin, args=(p, stdin.encode(enc)), daemon=True)
                feeder.start()
            rc = p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(p)  # also breaks the stdin pipe, unblocking a stuck feeder
            timed_out = True
            rc = 124
        if feeder is not None:
            feeder.join(timeout=5)

        out_f.seek(0)
        err_f.seek(0)
        out = out_f.read().decode(enc, errors="replace")
        err = err_f.read().decode(enc, errors="replace")

    if timed_out:
        err = (err + "\n" if err else "") + f"timed out after {timeout}s: {cmd[0]}"
    return CmdResult(rc, _redact(out, redact), _redact(err, redact))


def cli_available(name: str) -> bool:
    return shutil.which(name) is not None
