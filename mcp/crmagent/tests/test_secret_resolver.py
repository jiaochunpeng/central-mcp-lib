"""Tests for the keychain fallback that lets client_secret live in the OS keychain
instead of crm-profiles.ini. keyring is monkeypatched — no real keychain touched."""
import keyring

from crmagent import server


def test_ini_value_wins(monkeypatch):
    monkeypatch.setattr(keyring, "get_password", lambda s, u: "FROM-KEYCHAIN")
    # an ini value is returned as-is, keychain not consulted
    assert server._resolve_client_secret("beem-prod", "ini-secret") == "ini-secret"


def test_keychain_fallback_when_ini_blank(monkeypatch):
    monkeypatch.setattr(keyring, "get_password",
                        lambda s, u: "FROM-KEYCHAIN" if (s, u) == ("crmagent", "beem-prod") else None)
    assert server._resolve_client_secret("beem-prod", "") == "FROM-KEYCHAIN"


def test_empty_when_neither(monkeypatch):
    monkeypatch.setattr(keyring, "get_password", lambda s, u: None)
    assert server._resolve_client_secret("beem-prod", "") == ""
