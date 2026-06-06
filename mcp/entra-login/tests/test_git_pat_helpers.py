"""Tests for the gesture-gated Azure DevOps PAT helpers + DPAPI TTL cache.
crypto/cache are monkeypatched where a gesture would be needed; the cache roundtrip test
uses REAL Windows DPAPI against a temp file. No real Hello gesture or Credential Manager."""
import importlib.util
import io
from pathlib import Path

from entra_login import devops_cache

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def _load(filename: str):
    path = SCRIPTS / filename
    name = filename.replace("-", "_").replace(".py", "")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---- DPAPI TTL cache (real DPAPI, temp file) ----

def test_cache_roundtrip(monkeypatch, tmp_path):
    monkeypatch.setattr(devops_cache, "_CACHE", tmp_path / "c.bin")
    assert devops_cache.get() is None
    devops_cache.put("THE-PAT", ttl=900)
    assert devops_cache.get() == "THE-PAT"


def test_cache_expiry(monkeypatch, tmp_path):
    monkeypatch.setattr(devops_cache, "_CACHE", tmp_path / "c.bin")
    devops_cache.put("THE-PAT", ttl=-10)  # already expired
    assert devops_cache.get() is None


# ---- git credential helper ----

def test_git_cache_hit_no_gesture(monkeypatch, capsys):
    mod = _load("git-credential-winhello.py")
    monkeypatch.setattr(mod.devops_cache, "get", lambda: "CACHED-PAT")
    calls = {"n": 0}
    monkeypatch.setattr(mod.crypto, "decrypt_if_needed", lambda b: calls.__setitem__("n", calls["n"] + 1) or "X")
    monkeypatch.setattr("sys.stdin", io.StringIO("protocol=https\nhost=dev.azure.com\n\n"))
    assert mod.main(["get"]) == 0
    assert "password=CACHED-PAT" in capsys.readouterr().out
    assert calls["n"] == 0  # cache warm -> no decrypt / no gesture


def test_git_cache_miss_decrypts_and_caches(monkeypatch, capsys):
    mod = _load("git-credential-winhello.py")
    monkeypatch.setattr(mod.devops_cache, "get", lambda: None)
    put = {}
    monkeypatch.setattr(mod.devops_cache, "put", lambda v, ttl=None: put.__setitem__("v", v))
    monkeypatch.setenv(mod.ENV_VAR, "whc1:hello:BLOB")
    monkeypatch.setattr(mod.crypto, "decrypt_if_needed", lambda b: "FRESH-PAT")
    monkeypatch.setattr("sys.stdin", io.StringIO("protocol=https\nhost=dev.azure.com\n\n"))
    assert mod.main(["get"]) == 0
    assert "password=FRESH-PAT" in capsys.readouterr().out
    assert put["v"] == "FRESH-PAT"  # cached after the gesture


def test_git_declines_http(monkeypatch, capsys):
    mod = _load("git-credential-winhello.py")
    monkeypatch.setattr(mod.devops_cache, "get", lambda: "CACHED")
    monkeypatch.setattr("sys.stdin", io.StringIO("protocol=http\nhost=dev.azure.com\n\n"))
    assert mod.main(["get"]) == 0
    assert capsys.readouterr().out.strip() == ""  # http not served


def test_git_declines_other_host(monkeypatch, capsys):
    mod = _load("git-credential-winhello.py")
    monkeypatch.setattr(mod.devops_cache, "get", lambda: "CACHED")
    monkeypatch.setattr("sys.stdin", io.StringIO("protocol=https\nhost=github.com\n\n"))
    assert mod.main(["get"]) == 0
    assert capsys.readouterr().out.strip() == ""


def test_git_strips_cr(monkeypatch, capsys):
    mod = _load("git-credential-winhello.py")
    monkeypatch.setattr(mod.devops_cache, "get", lambda: "CACHED")
    monkeypatch.setattr("sys.stdin", io.StringIO("protocol=https\r\nhost=dev.azure.com\r\n\r\n"))
    assert mod.main(["get"]) == 0
    assert "password=CACHED" in capsys.readouterr().out  # \r stripped -> host matched


def test_git_noop_store(monkeypatch):
    mod = _load("git-credential-winhello.py")
    monkeypatch.setattr("sys.stdin", io.StringIO("protocol=https\nhost=dev.azure.com\n\n"))
    assert mod.main(["store"]) == 0


def test_git_decline_no_blob(monkeypatch, capsys):
    mod = _load("git-credential-winhello.py")
    monkeypatch.setattr(mod.devops_cache, "get", lambda: None)
    monkeypatch.delenv(mod.ENV_VAR, raising=False)
    monkeypatch.setattr("sys.stdin", io.StringIO("protocol=https\nhost=dev.azure.com\n\n"))
    assert mod.main(["get"]) == 0
    assert capsys.readouterr().out.strip() == ""


def test_git_decrypt_failure_rc1_no_secret_in_stderr(monkeypatch, capsys):
    mod = _load("git-credential-winhello.py")
    monkeypatch.setattr(mod.devops_cache, "get", lambda: None)
    monkeypatch.setenv(mod.ENV_VAR, "whc1:hello:BLOB")

    def boom(_b):
        raise RuntimeError("tripwire SUPER-SECRET-DETAIL")

    monkeypatch.setattr(mod.crypto, "decrypt_if_needed", boom)
    monkeypatch.setattr("sys.stdin", io.StringIO("protocol=https\nhost=dev.azure.com\n\n"))
    assert mod.main(["get"]) == 1
    assert "SUPER-SECRET-DETAIL" not in capsys.readouterr().err  # only the exception type name


# ---- bash helper ----

def test_bash_cache_hit(monkeypatch, capsys):
    mod = _load("entra-devops-pat.py")
    monkeypatch.setattr(mod.devops_cache, "get", lambda: "CACHED-PAT")
    assert mod.main() == 0
    assert capsys.readouterr().out == "CACHED-PAT"


def test_bash_cache_miss(monkeypatch, capsys):
    mod = _load("entra-devops-pat.py")
    monkeypatch.setattr(mod.devops_cache, "get", lambda: None)
    monkeypatch.setattr(mod.devops_cache, "put", lambda v, ttl=None: None)
    monkeypatch.setenv(mod.ENV_VAR, "whc1:hello:BLOB")
    monkeypatch.setattr(mod.crypto, "decrypt_if_needed", lambda b: "FRESH-PAT")
    assert mod.main() == 0
    assert capsys.readouterr().out == "FRESH-PAT"


def test_bash_no_blob_errors(monkeypatch):
    mod = _load("entra-devops-pat.py")
    monkeypatch.setattr(mod.devops_cache, "get", lambda: None)
    monkeypatch.delenv(mod.ENV_VAR, raising=False)
    assert mod.main() == 1


# ---- migration ----

def test_migration_sets_env_wires_git_never_plaintext(monkeypatch, capsys):
    mod = _load("migrate-devops-pat.py")
    calls = {}
    monkeypatch.setattr(mod, "_pat_from_gcm", lambda: "SUPER-SECRET-PAT")
    monkeypatch.setattr(mod.crypto, "encrypt", lambda v: "whc1:hello:ENC")
    monkeypatch.setattr(mod.crypto, "is_blob", lambda v: True)
    monkeypatch.setattr(mod, "_set_env_var", lambda n, v: calls.__setitem__("env", (n, v)) or True)
    monkeypatch.setattr(mod, "_wire_git", lambda: calls.__setitem__("wired", True) or True)
    assert mod.main([]) == 0
    out = capsys.readouterr().out
    assert calls["env"] == ("BEEM_DEVOPS_PAT_BLOB", "whc1:hello:ENC")
    assert calls.get("wired") is True
    assert "SUPER-SECRET-PAT" not in out


def test_migration_aborts_when_encryption_disabled(monkeypatch, capsys):
    mod = _load("migrate-devops-pat.py")
    calls = {}
    monkeypatch.setattr(mod, "_pat_from_gcm", lambda: "SUPER-SECRET-PAT")
    monkeypatch.setattr(mod.crypto, "encrypt", lambda v: v)
    monkeypatch.setattr(mod.crypto, "is_blob", lambda v: False)
    monkeypatch.setattr(mod, "_set_env_var", lambda n, v: calls.__setitem__("env", True) or True)
    assert mod.main([]) == 1
    out = capsys.readouterr().out
    assert "PLAINTEXT" in out and "env" not in calls and "SUPER-SECRET-PAT" not in out


def test_cleanup_gcm_deletes_all_targets(monkeypatch, capsys):
    mod = _load("migrate-devops-pat.py")
    monkeypatch.setattr(mod, "_gcm_targets",
                        lambda: ["git:https://dev.azure.com", "git:https://dev.azure.com/Beem-POC/x"])
    deleted = []

    def fake_run(cmd, **kw):
        if cmd[0] == "cmdkey" and len(cmd) > 1 and cmd[1].startswith("/delete:"):
            deleted.append(cmd[1])

        class R:
            returncode = 0
            stdout = ""
            stderr = ""

        return R()

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    assert mod.main(["--cleanup-gcm"]) == 0
    assert len(deleted) == 2
