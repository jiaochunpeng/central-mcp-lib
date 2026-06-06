"""Profile + bootstrap config loading from the entra-login INI file.

NO secrets are stored here. Profiles reference Key Vault secret *names*; the
bootstrap SP's client secret lives in the OS keychain (see ``bootstrap.py``).
"""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field
from pathlib import Path

BOOTSTRAP_SECTION = "bootstrap"
_RESERVED = {BOOTSTRAP_SECTION, "DEFAULT"}


def profiles_path() -> Path:
    """Location of the profiles INI. Override with ``$ENTRA_PROFILES_FILE``."""
    env = os.environ.get("ENTRA_PROFILES_FILE")
    if env:
        return Path(env).expanduser()
    return Path(__file__).resolve().parent.parent / "entra-profiles.ini"


def _split_services(raw: str) -> list[str]:
    return [s.strip().lower() for s in raw.replace(";", ",").split(",") if s.strip()]


def canonical_secret_names(
    name: str, services: list[str], auth_method: str = "service-principal"
) -> dict[str, str]:
    """Derive the Key Vault secret names a profile needs, from its name + services.

    e.g. profile 'beem-prod' -> {'sp_secret': 'entra-login-beem-prod-sp',
    'devops_pat_secret': 'entra-login-beem-prod-devops-pat'}.
    """
    svc = {s.strip().lower() for s in services}
    names: dict[str, str] = {}
    if auth_method == "service-principal" and (svc & {"azure", "fabric", "powerplatform"}):
        names["sp_secret"] = f"entra-login-{name}-sp"
    if "devops" in svc:
        names["devops_pat_secret"] = f"entra-login-{name}-devops-pat"
    return names


@dataclass
class BootstrapConfig:
    """Non-secret config for the SP that reads Key Vault. Its client secret lives
    in the OS keychain, not here."""

    tenant_id: str = ""
    client_id: str = ""
    vault: str = ""  # default vault URL used when a profile omits its own
    encryption: str = ""  # client-side encryption backend: none | hello | mock
    secret_store: str = ""  # default secret backend: keyvault | file | env  (empty -> keyvault)
    second_factor: str = ""  # none | keychain  (fold the pepper into new hello blobs)

    @property
    def configured(self) -> bool:
        return bool(self.tenant_id and self.client_id)


@dataclass
class Profile:
    name: str
    services: list[str] = field(default_factory=list)
    auth_method: str = "service-principal"  # service-principal | device-code | interactive
    tenant_id: str = ""
    client_id: str = ""
    subscription: str = ""
    key_vault: str = ""  # per-profile vault; falls back to BootstrapConfig.vault
    store: str = ""  # per-profile secret backend override: keyvault | file | env
    sp_secret_env: str = ""  # env var NAME holding the SP secret blob (env store)
    devops_pat_secret_env: str = ""  # env var NAME holding the PAT blob (env store)
    sp_secret: str = ""  # NAME of the SP client-secret entry in Key Vault
    devops_org: str = ""
    devops_pat_secret: str = ""  # NAME of the PAT entry in Key Vault
    powerplatform_url: str = ""
    username: str = ""

    def vault_for(self, bootstrap: BootstrapConfig) -> str:
        return self.key_vault or bootstrap.vault

    def store_for(self, bootstrap: BootstrapConfig) -> str:
        """Resolve the secret backend: profile override -> bootstrap default -> keyvault."""
        return (self.store or bootstrap.secret_store or "keyvault").strip().lower()

    def public_dict(self) -> dict:
        """Non-secret view safe to return to the model. Carries secret *names*
        (so the user knows what to store), never secret values."""
        return {
            "name": self.name,
            "services": self.services,
            "auth_method": self.auth_method,
            "tenant_id": self.tenant_id,
            "client_id": self.client_id,
            "subscription": self.subscription,
            "key_vault": self.key_vault,
            "store": self.store,
            "sp_secret_env": self.sp_secret_env,
            "devops_pat_secret_env": self.devops_pat_secret_env,
            "devops_org": self.devops_org,
            "powerplatform_url": self.powerplatform_url,
            "username": self.username,
            "secret_names": {
                k: v
                for k, v in {
                    "sp_secret": self.sp_secret,
                    "devops_pat_secret": self.devops_pat_secret,
                }.items()
                if v
            },
        }


def _read_parser(path: Path) -> configparser.ConfigParser:
    parser = configparser.ConfigParser()
    if path.exists():
        parser.read(path, encoding="utf-8")
    return parser


def load_bootstrap(path: Path | None = None) -> BootstrapConfig:
    path = path or profiles_path()
    parser = _read_parser(path)
    if not parser.has_section(BOOTSTRAP_SECTION):
        return BootstrapConfig()
    s = parser[BOOTSTRAP_SECTION]
    return BootstrapConfig(
        tenant_id=s.get("tenant_id", ""),
        client_id=s.get("client_id", ""),
        vault=s.get("vault", ""),
        encryption=s.get("encryption", ""),
        secret_store=s.get("secret_store", ""),
        second_factor=s.get("second_factor", ""),
    )


def _profile_from_section(name: str, s: configparser.SectionProxy) -> Profile:
    return Profile(
        name=name,
        services=_split_services(s.get("services", "")),
        auth_method=s.get("auth_method", "service-principal"),
        tenant_id=s.get("tenant_id", ""),
        client_id=s.get("client_id", ""),
        subscription=s.get("subscription", ""),
        key_vault=s.get("key_vault", ""),
        store=s.get("store", ""),
        sp_secret_env=s.get("sp_secret_env", ""),
        devops_pat_secret_env=s.get("devops_pat_secret_env", ""),
        sp_secret=s.get("sp_secret", ""),
        devops_org=s.get("devops_org", ""),
        devops_pat_secret=s.get("devops_pat_secret", ""),
        powerplatform_url=s.get("powerplatform_url", ""),
        username=s.get("username", ""),
    )


def load_profiles(path: Path | None = None) -> dict[str, Profile]:
    path = path or profiles_path()
    parser = _read_parser(path)
    return {
        name: _profile_from_section(name, parser[name])
        for name in parser.sections()
        if name not in _RESERVED
    }


def get_profile(name: str, path: Path | None = None) -> Profile | None:
    return load_profiles(path).get(name)


def _profile_to_dict(p: Profile) -> dict:
    d = {
        "services": ", ".join(p.services),
        "auth_method": p.auth_method,
        "tenant_id": p.tenant_id,
        "client_id": p.client_id,
        "subscription": p.subscription,
        "key_vault": p.key_vault,
        "store": p.store,
        "sp_secret_env": p.sp_secret_env,
        "devops_pat_secret_env": p.devops_pat_secret_env,
        "sp_secret": p.sp_secret,
        "devops_org": p.devops_org,
        "devops_pat_secret": p.devops_pat_secret,
        "powerplatform_url": p.powerplatform_url,
        "username": p.username,
    }
    return {k: v for k, v in d.items() if v}


def save_profile(p: Profile, path: Path | None = None) -> None:
    path = path or profiles_path()
    parser = _read_parser(path)
    if parser.has_section(p.name):
        parser.remove_section(p.name)
    parser.add_section(p.name)
    for k, v in _profile_to_dict(p).items():
        parser.set(p.name, k, v)
    _write_parser(parser, path)


def remove_profile(name: str, path: Path | None = None) -> bool:
    path = path or profiles_path()
    parser = _read_parser(path)
    if not parser.has_section(name):
        return False
    parser.remove_section(name)
    _write_parser(parser, path)
    return True


def _write_parser(parser: configparser.ConfigParser, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        parser.write(f)
    # The INI holds no secrets, but it is user-scoped config — restrict on POSIX.
    if os.name != "nt":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
