"""Verify the migration moves the secret to the keychain, blanks the ini, and never
prints the value. Uses a temp ini + monkeypatched keyring — no real secret/keychain."""
import configparser
import importlib.util
from pathlib import Path

import keyring

_SCRIPT = Path(r"C:/Users/jjiao/.agents/mcp/crmagent/scripts/migrate-crm-secret.py")


def _load():
    spec = importlib.util.spec_from_file_location("migrate_crm_secret", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_moves_to_keychain_blanks_ini_no_plaintext(tmp_path, monkeypatch, capsys):
    ini = tmp_path / "crm-profiles.ini"
    ini.write_text(
        "[beem-prod]\nclient_id = abc\nclient_secret = SUPER-SECRET-VALUE\ncrm_url = https://x/\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CRM_PROFILES_FILE", str(ini))  # module reads this at import
    stored = {}
    monkeypatch.setattr(keyring, "set_password", lambda s, u, v: stored.__setitem__((s, u), v))

    mod = _load()
    rc = mod.main([])
    out = capsys.readouterr().out

    assert rc == 0
    assert stored[("crmagent", "beem-prod")] == "SUPER-SECRET-VALUE"  # value went to keychain
    assert "SUPER-SECRET-VALUE" not in out                            # never printed
    c = configparser.ConfigParser()
    c.read(ini)
    assert c["beem-prod"]["client_secret"] == ""                      # blanked in the ini
