from entra_login import server, crypto, secret_store
from entra_login.profiles import BootstrapConfig, Profile


class _FakeStore(secret_store.SecretStore):
    def __init__(self, present):
        self._present = present
    def configured(self, kind): return True
    def exists(self, kind): return self._present
    def get(self, kind): return "plaintext-value"
    def set(self, kind, value): ...
    def describe(self): return "fake"


def test_secret_for_returns_value(monkeypatch):
    monkeypatch.setattr(server.secret_store, "get_store", lambda p, c: _FakeStore(present=True))
    monkeypatch.setattr(server.crypto, "decrypt_if_needed", lambda v: v)
    val = server._secret_for(Profile(name="dev", sp_secret="n"), BootstrapConfig(), "sp")
    assert val == "plaintext-value"


def test_secret_for_none_when_not_configured(monkeypatch):
    class _Unconfigured(_FakeStore):
        def configured(self, kind): return False
    monkeypatch.setattr(server.secret_store, "get_store", lambda p, c: _Unconfigured(present=False))
    val = server._secret_for(Profile(name="dev"), BootstrapConfig(), "devops_pat")
    assert val is None
