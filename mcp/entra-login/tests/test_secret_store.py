from entra_login.profiles import BootstrapConfig, Profile, load_bootstrap, save_profile, get_profile


def test_bootstrap_reads_store_fields(tmp_path, monkeypatch):
    ini = tmp_path / "p.ini"
    ini.write_text(
        "[bootstrap]\ntenant_id=t\nclient_id=c\nsecret_store=file\nsecond_factor=keychain\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("ENTRA_PROFILES_FILE", str(ini))
    cfg = load_bootstrap()
    assert cfg.secret_store == "file"
    assert cfg.second_factor == "keychain"


def test_profile_store_fields_roundtrip(tmp_path, monkeypatch):
    ini = tmp_path / "p.ini"
    ini.write_text("[bootstrap]\ntenant_id=t\nclient_id=c\n", encoding="utf-8")
    monkeypatch.setenv("ENTRA_PROFILES_FILE", str(ini))
    save_profile(Profile(name="dev", store="env", sp_secret_env="DEV_SP", devops_pat_secret_env="DEV_PAT"))
    p = get_profile("dev")
    assert p.store == "env"
    assert p.sp_secret_env == "DEV_SP"
    assert p.devops_pat_secret_env == "DEV_PAT"


def test_store_for_resolution():
    assert Profile(name="a", store="env").store_for(BootstrapConfig(secret_store="file")) == "env"
    assert Profile(name="b").store_for(BootstrapConfig(secret_store="file")) == "file"
    assert Profile(name="c").store_for(BootstrapConfig()) == "keyvault"


import pytest

from entra_login.secret_store import (
    SecretStore, SecretStoreError, KeyVaultStore, FileStore, EnvStore, get_store,
)


def test_file_store_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRA_LOGIN_SECRETS_FILE", str(tmp_path / "secrets.ini"))
    prof = Profile(name="dev", sp_secret="entra-login-dev-sp")
    store = get_store(prof, BootstrapConfig(secret_store="file"))
    assert isinstance(store, FileStore)
    assert store.configured("sp") is True
    assert store.exists("sp") is False
    store.set("sp", "whc1:hello:AAA")
    assert store.exists("sp") is True
    assert store.get("sp") == "whc1:hello:AAA"
    with pytest.raises(SecretStoreError):
        store.get("devops-pat")  # not configured -> not present


def test_env_store(monkeypatch):
    prof = Profile(name="dev", sp_secret_env="DEV_SP_BLOB")
    store = get_store(prof, BootstrapConfig(secret_store="env"))
    assert isinstance(store, EnvStore)
    assert store.configured("sp") is True
    assert store.exists("sp") is False
    monkeypatch.setenv("DEV_SP_BLOB", "whc1:hello:BBB")
    assert store.exists("sp") is True
    assert store.get("sp") == "whc1:hello:BBB"
    with pytest.raises(SecretStoreError):
        store.set("sp", "x")  # read-only from the server


def test_get_store_selection():
    cfg = BootstrapConfig(secret_store="file")
    assert isinstance(get_store(Profile(name="a", store="keyvault", key_vault="https://v/"), cfg), KeyVaultStore)
    assert isinstance(get_store(Profile(name="b"), cfg), FileStore)
    assert isinstance(get_store(Profile(name="c"), BootstrapConfig()), KeyVaultStore)
    with pytest.raises(SecretStoreError):
        get_store(Profile(name="d", store="bogus"), cfg)


def test_kind_normalization(tmp_path, monkeypatch):
    monkeypatch.setenv("ENTRA_LOGIN_SECRETS_FILE", str(tmp_path / "s.ini"))
    prof = Profile(name="dev", devops_pat_secret="entra-login-dev-devops-pat")
    store = get_store(prof, BootstrapConfig(secret_store="file"))
    store.set("devops_pat", "whc1:hello:CCC")     # underscore form
    assert store.get("devops-pat") == "whc1:hello:CCC"  # hyphen form
