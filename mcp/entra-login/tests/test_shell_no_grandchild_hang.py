"""shell.run must return when the DIRECT child exits — not wait for grandchildren.

Reproduces the az-telemetry hang: ``az`` exits quickly but spawns a detached
telemetry child that inherits the stdout/stderr handles. With pipe-based capture,
``communicate()`` blocks until the grandchild exits too (EOF never arrives while
any inherited write handle is open). Seen live 2026-06-11: ``az devops login``
exited in 0.7 s but the MCP ``login`` tool hung for minutes.
"""
from __future__ import annotations

import os
import sys
import time

import pytest

from entra_login.shell import run

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows-only repro (cmd /c start /b)")

# Direct child (cmd) exits immediately; `start /b` leaves a grandchild that
# inherits cmd's stdout/stderr handles and holds them for HOLD_SECONDS.
HOLD_SECONDS = 8
GRANDCHILD_CMD = [
    "cmd", "/c",
    f"echo direct-child-output && start /b powershell -NoProfile -Command Start-Sleep -Seconds {HOLD_SECONDS}",
]


def test_returns_when_direct_child_exits_despite_grandchild_holding_handles():
    t0 = time.monotonic()
    res = run(GRANDCHILD_CMD, timeout=HOLD_SECONDS * 4)
    elapsed = time.monotonic() - t0
    assert res.ok, f"repro command failed: rc={res.returncode} stderr={res.stderr!r}"
    assert "direct-child-output" in res.stdout
    assert elapsed < HOLD_SECONDS / 2, (
        f"run() took {elapsed:.1f}s — blocked on the grandchild's inherited pipe "
        f"handles instead of returning when the direct child exited"
    )


def test_stdin_to_instantly_exiting_child_returns_result_not_raise():
    """Child exits without reading stdin -> the flush-on-close OSError must be
    swallowed and the child's rc returned (panel finding: close() sat outside
    the except, so EINVAL/BrokenPipe escaped run())."""
    for _ in range(5):  # narrow race; a few iterations to give it a chance
        res = run(["cmd", "/c", "exit 7"], stdin="never-read\n")
        assert res.returncode == 7


def test_oversized_unread_stdin_respects_timeout():
    """stdin larger than the pipe buffer, child never reads it: the feeder
    thread must not block run() past the timeout (panel finding: the write
    previously ran before wait(), outside timeout coverage)."""
    t0 = time.monotonic()
    res = run(
        ["powershell", "-NoProfile", "-Command", "Start-Sleep -Seconds 30"],
        stdin="x" * 1_000_000,
        timeout=3,
    )
    elapsed = time.monotonic() - t0
    assert res.returncode == 124
    assert elapsed < 15, f"oversized stdin blocked run() for {elapsed:.1f}s"


def test_timeout_kill_does_not_block_forever():
    """After a timeout, run() must return promptly (kill the tree, don't re-block
    in a second communicate() on handles the dead child's children still hold)."""
    t0 = time.monotonic()
    res = run(
        ["cmd", "/c", f"start /b powershell -NoProfile -Command Start-Sleep -Seconds {HOLD_SECONDS} && powershell -NoProfile -Command Start-Sleep -Seconds {HOLD_SECONDS}"],
        timeout=2,
    )
    elapsed = time.monotonic() - t0
    assert elapsed < HOLD_SECONDS, f"timeout path blocked for {elapsed:.1f}s"
    sys.stderr.write(f"timeout path returned rc={res.returncode} in {elapsed:.1f}s\n")
