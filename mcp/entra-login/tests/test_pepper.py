from entra_login import pepper


def _fake_keyring(monkeypatch):
    store = {}
    monkeypatch.setattr(pepper.keyring, "get_password", lambda s, u: store.get((s, u)))
    monkeypatch.setattr(pepper.keyring, "set_password", lambda s, u, v: store.__setitem__((s, u), v))
    return store


def test_get_returns_none_when_absent(monkeypatch):
    _fake_keyring(monkeypatch)
    assert pepper.get() is None
    assert pepper.exists() is False


def test_get_or_create_is_idempotent(monkeypatch):
    _fake_keyring(monkeypatch)
    p1 = pepper.get_or_create()
    assert isinstance(p1, bytes) and len(p1) == 32
    p2 = pepper.get_or_create()
    assert p1 == p2
    assert pepper.exists() is True
    assert pepper.get() == p1
