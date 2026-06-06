from pathlib import Path

from entra_login import profiles


def test_roundtrip(tmp_path: Path):
    ini = tmp_path / "p.ini"
    p = profiles.Profile(
        name="demo",
        services=["azure", "devops"],
        tenant_id="t",
        client_id="c",
        subscription="sub",
        key_vault="https://v.vault.azure.net/",
        sp_secret="demo-sp",
        devops_org="https://dev.azure.com/org",
        devops_pat_secret="demo-pat",
    )
    profiles.save_profile(p, ini)
    loaded = profiles.load_profiles(ini)
    assert "demo" in loaded
    g = loaded["demo"]
    assert g.services == ["azure", "devops"]
    assert g.sp_secret == "demo-sp"
    assert g.devops_org.endswith("/org")
    assert g.auth_method == "service-principal"


def test_public_dict_carries_names_not_values():
    p = profiles.Profile(name="x", services=["azure"], sp_secret="x-sp", devops_pat_secret="x-pat")
    pub = p.public_dict()
    assert pub["secret_names"] == {"sp_secret": "x-sp", "devops_pat_secret": "x-pat"}
    # The public view must not carry any password/secret-value style key.
    assert "password" not in pub and "secret_value" not in pub and "sp_secret" not in pub


def test_bootstrap_section_excluded_from_profiles(tmp_path: Path):
    ini = tmp_path / "p.ini"
    ini.write_text(
        "[bootstrap]\ntenant_id = t\nclient_id = c\nvault = https://v/\n\n"
        "[prod]\nservices = azure\ntenant_id = t2\nclient_id = c2\n",
        encoding="utf-8",
    )
    cfg = profiles.load_bootstrap(ini)
    assert cfg.configured and cfg.vault == "https://v/"
    profs = profiles.load_profiles(ini)
    assert set(profs) == {"prod"}


def test_vault_fallback_to_bootstrap_default():
    cfg = profiles.BootstrapConfig(tenant_id="t", client_id="c", vault="https://default/")
    p = profiles.Profile(name="x", services=["azure"])
    assert p.vault_for(cfg) == "https://default/"
    p.key_vault = "https://own/"
    assert p.vault_for(cfg) == "https://own/"


def test_canonical_secret_names():
    n = profiles.canonical_secret_names("beem-prod", ["azure", "devops", "fabric"])
    assert n == {
        "sp_secret": "entra-login-beem-prod-sp",
        "devops_pat_secret": "entra-login-beem-prod-devops-pat",
    }
    # devops-only profile needs only a PAT, no SP secret
    assert profiles.canonical_secret_names("x", ["devops"]) == {
        "devops_pat_secret": "entra-login-x-devops-pat"
    }
    # interactive azure needs no stored SP secret
    assert profiles.canonical_secret_names("y", ["azure"], auth_method="interactive") == {}


def test_remove_profile(tmp_path: Path):
    ini = tmp_path / "p.ini"
    profiles.save_profile(profiles.Profile(name="a", services=["azure"]), ini)
    profiles.save_profile(profiles.Profile(name="b", services=["devops"]), ini)
    assert set(profiles.load_profiles(ini)) == {"a", "b"}
    assert profiles.remove_profile("a", ini) is True
    assert set(profiles.load_profiles(ini)) == {"b"}
    assert profiles.remove_profile("missing", ini) is False
