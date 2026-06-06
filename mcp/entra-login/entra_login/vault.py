"""Read/write per-profile secrets in Azure Key Vault using the bootstrap SP.

The bootstrap SP credential is independent of the ``az`` CLI context, so it stays
valid even after an SP ``az login`` overwrites that context. Secret *values* are
handed only to the internal login adapters and are never surfaced to the model.
"""
from __future__ import annotations

from .profiles import BootstrapConfig
from . import bootstrap


class VaultError(RuntimeError):
    pass


def _credential(cfg: BootstrapConfig):
    from azure.identity import ClientSecretCredential

    if not cfg.configured:
        raise VaultError(
            "Bootstrap SP not configured: set [bootstrap] tenant_id and client_id "
            "in entra-profiles.ini."
        )
    secret = bootstrap.get_bootstrap_secret()
    if not secret:
        raise VaultError(
            "Bootstrap SP secret not set. Run scripts/set-bootstrap-sp.py "
            "(it stores it in the OS keychain)."
        )
    return ClientSecretCredential(cfg.tenant_id, cfg.client_id, secret)


def _client(vault_url: str, cfg: BootstrapConfig):
    from azure.keyvault.secrets import SecretClient

    if not vault_url:
        raise VaultError(
            "No Key Vault URL for this profile (set key_vault, or [bootstrap] vault as default)."
        )
    return SecretClient(vault_url=vault_url, credential=_credential(cfg))


def get_secret(vault_url: str, cfg: BootstrapConfig, name: str) -> str:
    if not name:
        raise VaultError("No secret name given.")
    try:
        return _client(vault_url, cfg).get_secret(name).value
    except VaultError:
        raise
    except Exception as e:  # azure SDK / network errors
        raise VaultError(
            f"Failed to read secret '{name}' from {vault_url}: {type(e).__name__}: {e}"
        ) from e


def secret_exists(vault_url: str, cfg: BootstrapConfig, name: str) -> bool:
    from azure.core.exceptions import ResourceNotFoundError

    try:
        _client(vault_url, cfg).get_secret(name)
        return True
    except VaultError:
        raise
    except ResourceNotFoundError:
        return False
    except Exception as e:
        raise VaultError(
            f"Could not check secret '{name}': {type(e).__name__}: {e}"
        ) from e


def set_secret(vault_url: str, cfg: BootstrapConfig, name: str, value: str) -> None:
    _client(vault_url, cfg).set_secret(name, value)
