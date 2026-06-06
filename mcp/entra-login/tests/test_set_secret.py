import importlib.util
from pathlib import Path

from entra_login.profiles import BootstrapConfig, Profile
from entra_login import secret_store


def _load_set_secret():
    path = Path(__file__).resolve().parent.parent / "scripts" / "set-secret.py"
    spec = importlib.util.spec_from_file_location("set_secret", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_persist_file_store(tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRA_LOGIN_SECRETS_FILE", str(tmp_path / "secrets.ini"))
    ss = _load_set_secret()
    store = secret_store.get_store(Profile(name="dev", sp_secret="entra-login-dev-sp"),
                                   BootstrapConfig(secret_store="file"))
    assert ss._persist(store, "sp", "whc1:hello:AAA") == 0
    assert store.get("sp") == "whc1:hello:AAA"


def test_persist_env_store_prints_and_does_not_store(capsys, monkeypatch):
    ss = _load_set_secret()
    store = secret_store.get_store(Profile(name="dev", sp_secret_env="DEV_SP_BLOB"),
                                   BootstrapConfig(secret_store="env"))
    rc = ss._persist(store, "sp", "whc1:hello:BBB")
    assert rc == 0
    out = capsys.readouterr().out
    assert "DEV_SP_BLOB" in out and "whc1:hello:BBB" in out
