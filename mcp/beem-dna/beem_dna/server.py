"""MCP server exposing mocked Fiserv DNA + Adjudicator-gated writes.

Claude Code auto-launches this via `.mcp.json` at the project root. The
agent loop, conversation surface, and voice are all Claude Code — this
process is just the tool layer.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from .adjudicator import adjudicate
from .dna_client import DNAClient, MockDNAClient
from .models import CreateCheckingAccountIntent, Rejection

# Log to stderr only — stdout is the MCP protocol channel.
logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="%(asctime)s [beem-dna] %(levelname)s %(message)s",
)
log = logging.getLogger("beem-dna")


def _load_env_file(path: Path) -> int:
    """Load `KEY=value` lines from a .env file into os.environ.

    Lives here rather than as a python-dotenv dep to keep this server's
    dependency surface tight. Existing env vars win over file values so a
    caller can still override per-launch via `.mcp.json` env block.
    """
    if not path.is_file():
        return 0
    loaded = 0
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if not key or key in os.environ:
            continue
        os.environ[key] = val
        loaded += 1
    return loaded


# credentials.env sits next to this package in the central MCP lib
# (~/.agents/mcp/beem-dna/). Loaded unconditionally so live mode picks up
# Fiserv keys without the project tree needing to know them. Safe in mock
# mode — unused vars just sit in os.environ.
_loaded = _load_env_file(Path(__file__).resolve().parent.parent / "credentials.env")
if _loaded:
    log.info("loaded %d vars from credentials.env", _loaded)

MEMBER_ID = os.environ.get("POC_MEMBER_ID", "M12345")
DNA_MODE = os.environ.get("BEEM_DNA_MODE", "mock").lower()
log.info("starting beem-dna MCP server for member %s (dna_mode=%s)", MEMBER_ID, DNA_MODE)


def _build_dna_client() -> DNAClient:
    if DNA_MODE == "live":
        # Imported lazily so the mock-only path doesn't need httpx-time config.
        from .fiserv_dna_client import FiservConfig, FiservDNAClient

        cfg = FiservConfig.from_env()
        log.info("dna_mode=live: FiservDNAClient against %s (OrgId=%s)", cfg.host_url, cfg.org_id)
        return FiservDNAClient(cfg)
    if DNA_MODE != "mock":
        log.warning("BEEM_DNA_MODE=%r is not recognised; falling back to mock", DNA_MODE)
    log.info("dna_mode=mock: MockDNAClient (in-memory)")
    return MockDNAClient()


_dna: DNAClient = _build_dna_client()

mcp = FastMCP("beem-dna")


def _json(payload: Any) -> str:
    def default(o: Any) -> Any:
        if isinstance(o, Decimal):
            return str(o)
        raise TypeError(f"not serializable: {type(o)}")
    return json.dumps(payload, default=default, indent=2)


# DNA APIs each MCP tool wraps. Keep names verbatim from the Postman
# trial collection so anyone can grep them back to source under
# `reference/Banking_Hub_DNA_Trial_Plan_Postman_Collection/`.
# See doc/api-mcp-skill-layering.md for the rationale.
API_CALLS_GET_MEMBER_PROFILE = [
    "Get Party By Member Num Org",  # Party Service
    "Get Address",                  # Party Account Service
]
API_CALLS_LIST_ACCOUNTS = [
    "Get Party Account Relationship - ByPerson",  # Party Account Relationship Service
    "Get Multiple Accounts",                      # Multi Account Service
]
API_CALLS_GET_TRANSACTIONS = [
    "Get Account Transaction History - {DDA|SDA|CDA|LOAN}",  # Account Transaction Service
]
API_CALLS_SUBMIT_INTENT_CREATE_CHEQUING_BASE = [
    "Add Account - DDA",       # Account Service
    "Add eAgreement",          # eAgreement Service
    "Get Account Details - DDA",  # Account Service (read-back)
]
API_CALLS_SUBMIT_INTENT_ONE_TIME_XFER = "Add Transfer - One Time"  # Payments Service


@mcp.tool()
def get_member_profile() -> str:
    """Return the profile for the signed-in Beem member: full name, preferred name,
    address, contact info, member-since date, branch, and language preference.
    Takes no arguments — always operates on the signed-in member.

    Wraps DNA APIs: Get Party By Member Num Org, Get Address. The names of
    the underlying DNA APIs are included in the response under `_api_calls`
    — surface them when asked how an answer was produced.
    """
    profile = _dna.get_member_profile(MEMBER_ID)
    log.info("get_member_profile -> %s", profile["full_name"])
    return _json({**profile, "_api_calls": API_CALLS_GET_MEMBER_PROFILE})


@mcp.tool()
def list_accounts() -> str:
    """List all active accounts owned by the signed-in member. Returns
    account_id, masked account number, type, nickname, balance (CAD), and status.
    Takes no arguments.

    Wraps DNA APIs: Get Party Account Relationship - ByPerson, Get Multiple
    Accounts. The names of the underlying DNA APIs are included in the
    response under `_api_calls` — surface them when asked how an answer
    was produced.
    """
    accounts = _dna.list_accounts(MEMBER_ID)
    log.info("list_accounts -> %d accounts", len(accounts))
    return _json({"accounts": accounts, "_api_calls": API_CALLS_LIST_ACCOUNTS})


@mcp.tool()
def get_transactions(account_id: str, days: int = 30) -> str:
    """Get recent transactions for one of the member's accounts.

    Use this for ANY question about transaction history or recent activity.

    Args:
        account_id: account_id returned by list_accounts (e.g. 'CHQ001').
        days: number of days of history (1-90). Default 30.

    Wraps DNA API: Get Account Transaction History (routed to the DDA / SDA
    / CDA / LOAN variant based on the account's type). The name of the
    underlying DNA API is included in the response under `_api_calls` —
    surface it when asked how an answer was produced.
    """
    days = max(1, min(days, 90))
    account = _dna.get_account(account_id)
    if account is None or account["member_id"] != MEMBER_ID:
        log.warning("get_transactions denied for %s (not owned)", account_id)
        return _json({"error": f"account {account_id} is not owned by the signed-in member"})
    txs = _dna.get_transactions(account_id, days)
    log.info("get_transactions %s %dd -> %d txns", account_id, days, len(txs))
    return _json({
        "account_id": account_id,
        "days": days,
        "transactions": txs,
        "_api_calls": API_CALLS_GET_TRANSACTIONS,
    })


@mcp.tool()
def submit_intent(
    intent_type: str,
    account_nickname: str,
    justification: str,
    initial_deposit_cad: float | None = None,
    source_account_id: str | None = None,
) -> str:
    """Submit a structured Intent for a member-affecting action.

    This is the ONLY way to open a new account in this POC. A deterministic
    Adjudicator validates the Intent (ownership, available balance, duplicates,
    account-count cap) and either executes it or returns a structured Rejection.

    ALWAYS confirm the specifics with the member before calling this tool.

    Args:
        intent_type: must be 'create_checking_account' (only option in this POC).
        account_nickname: member-chosen nickname for the new account (1-40 chars).
        justification: short reason for the action (audit trail).
        initial_deposit_cad: optional opening deposit in CAD (>= 0). If > 0,
            source_account_id is required.
        source_account_id: required when initial_deposit_cad > 0 — the existing
            account to fund the opening deposit from.

    On approval, wraps these DNA APIs in order: Add Account - DDA, Add eAgreement,
    Add Transfer - One Time (only if there is an opening deposit), Get Account
    Details - DDA. On rejection, no DNA call is made. The names of the underlying
    DNA APIs are included in the response under `_api_calls` — surface them when
    asked how the action was carried out.
    """
    if intent_type != "create_checking_account":
        return _json({"error": f"unsupported intent_type: {intent_type!r}"})

    deposit = Decimal(str(initial_deposit_cad)) if initial_deposit_cad else None
    try:
        intent = CreateCheckingAccountIntent(
            member_id=MEMBER_ID,
            account_nickname=account_nickname,
            initial_deposit_cad=deposit,
            source_account_id=source_account_id,
            justification=justification,
        )
    except Exception as exc:
        log.warning("intent validation failed: %s", exc)
        return _json({"outcome": "rejected", "rejection": {
            "rejection_code": "INVALID_INTENT_SHAPE",
            "reason": str(exc),
        }, "_api_calls": []})  # nothing reached DNA

    decision = adjudicate(intent, _dna)
    if isinstance(decision, Rejection):
        log.info("Adjudicator REJECTED: %s", decision.rejection_code)
        return _json({
            "outcome": "rejected",
            "rejection": decision.model_dump(mode="json"),
            "_api_calls": [],  # nothing reached DNA
        })

    command = decision
    log.info("Adjudicator APPROVED -> %s", command.command_id)
    new_account = _dna.create_checking_account(
        member_id=command.member_id,
        nickname=command.account_nickname,
        initial_deposit_cad=command.initial_deposit_cad,
        source_account_id=command.source_account_id,
    )
    log.info("executed -> opened %s", new_account["account_id_masked"])
    api_calls = list(API_CALLS_SUBMIT_INTENT_CREATE_CHEQUING_BASE)
    if command.initial_deposit_cad and command.initial_deposit_cad > 0:
        # Insert the funding transfer between account-open and read-back.
        api_calls.insert(2, API_CALLS_SUBMIT_INTENT_ONE_TIME_XFER)
    return _json({
        "outcome": "executed",
        "command_id": command.command_id,
        "account": new_account,
        "_api_calls": api_calls,
    })


if __name__ == "__main__":
    mcp.run()
