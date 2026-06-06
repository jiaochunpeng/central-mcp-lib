"""Live Fiserv Banking Hub DNA client.

Implements the same `DNAClient` Protocol as `MockDNAClient`, so swapping
between them is a one-line change in `mcp_server.py`. Read methods only
for now — see TODOs on `create_checking_account` for the write flow.

Auth model (verified by `scripts/probe_fiserv.py`):
- Token URL: OAuth2 client_credentials, HTTP Basic with API key/secret,
  body `grant_type=client_credentials`. Returns `{access_token, expires_in, token_type}`.
- Each authenticated call needs:
    Authorization: Bearer <token>
    Content-Type:  application/json
    EFXHeader:     {"OrganizationId":"<orgId>","TrnId":"<uuid>",
                    "Context":{"Channel":"WEB","ClientAppName":"WEB"}}

Account-ID translation. Internal `account_id` is encoded as
`"{AcctType}-{AcctId}"` (e.g. `"DDA-700019137"`) so each call can recover
the DNA `AcctType` without a stateful cache. `MockDNAClient` keeps its
own `"CHQ001"`-style IDs unchanged.
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx

log = logging.getLogger(__name__)

# These four DNA AcctType codes are what the trial Postman collection
# exercises. Anything else lands in 'Other' until we wire more variants.
_DNA_TYPE_TO_DISPLAY = {
    "DDA": "Chequing",
    "SDA": "Savings",
    "CDA": "Term Deposit",
    "LOAN": "Loan",
}


def _encode_account_id(acct_type: str, acct_id: str) -> str:
    return f"{acct_type}-{acct_id}"


def _decode_account_id(account_id: str) -> tuple[str, str]:
    """('DDA-700019137') -> ('DDA', '700019137'). Raises ValueError on bad shape."""
    if "-" not in account_id:
        raise ValueError(f"account_id {account_id!r} must be '<AcctType>-<AcctId>'")
    acct_type, _, acct_id = account_id.partition("-")
    if acct_type not in _DNA_TYPE_TO_DISPLAY:
        raise ValueError(f"unknown DNA AcctType {acct_type!r} in account_id {account_id!r}")
    if not acct_id:
        raise ValueError(f"account_id {account_id!r} is missing the DNA AcctId")
    return acct_type, acct_id


def _mask_account(acct_id: str) -> str:
    return f"***{acct_id[-4:]}"


def _first_bal(bal_list: list[dict], bal_type: str) -> Decimal:
    """Pull the first AcctBal entry of the named type; return 0 if absent."""
    for entry in bal_list or []:
        if entry.get("BalType") == bal_type:
            cur = entry.get("CurAmt", {})
            amt = cur.get("Amt")
            if amt is not None:
                return Decimal(str(amt))
    return Decimal("0")


@dataclass
class FiservConfig:
    api_key: str
    api_secret: str
    token_url: str
    host_url: str
    org_id: str
    # Maps internal member_id -> DNA PartyIdent (numeric MemberNum string).
    # For the POC we only know how to resolve one member.
    member_party_idents: dict[str, str]

    @classmethod
    def from_env(cls) -> "FiservConfig":
        missing = [
            k for k in ("FISERV_API_KEY", "FISERV_API_SECRET", "FISERV_TOKEN_URL", "FISERV_HOST_URL")
            if not os.environ.get(k)
        ]
        if missing:
            raise RuntimeError(f"FiservConfig missing env vars: {', '.join(missing)}")
        # Member mapping: e.g. BEEM_M12345_PARTY_IDENT=84
        party_map: dict[str, str] = {}
        for key, val in os.environ.items():
            if key.startswith("BEEM_") and key.endswith("_PARTY_IDENT") and val:
                # BEEM_M12345_PARTY_IDENT -> member_id = "M12345"
                member_id = key[len("BEEM_"):-len("_PARTY_IDENT")]
                party_map[member_id] = val
        return cls(
            api_key=os.environ["FISERV_API_KEY"],
            api_secret=os.environ["FISERV_API_SECRET"],
            token_url=os.environ["FISERV_TOKEN_URL"],
            host_url=os.environ["FISERV_HOST_URL"].rstrip("/"),
            org_id=os.environ.get("FISERV_ORG_ID", "999950001"),
            member_party_idents=party_map,
        )


class FiservDNAClient:
    """Read-side DNA client. Writes are stubbed pending a real test tenant."""

    def __init__(self, config: FiservConfig, http: httpx.Client | None = None) -> None:
        self._cfg = config
        self._http = http or httpx.Client(timeout=httpx.Timeout(connect=10.0, read=30.0, write=15.0, pool=10.0))
        self._token: str | None = None
        # Monotonic timestamp at which the current token expires.
        self._token_expires_at: float = 0.0

    # ── auth ────────────────────────────────────────────────────────────────

    def _get_token(self, force: bool = False) -> str:
        now = time.monotonic()
        if not force and self._token and now < self._token_expires_at:
            return self._token
        r = self._http.post(
            self._cfg.token_url,
            auth=(self._cfg.api_key, self._cfg.api_secret),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={"grant_type": "client_credentials"},
        )
        r.raise_for_status()
        payload = r.json()
        token = payload.get("access_token")
        if not token:
            raise RuntimeError(f"token response missing access_token: {payload}")
        # `expires_in` is reportedly in ms on this gateway (~900_000 = 15 min).
        # Treat any value > 10_000 as ms; refresh 60s early.
        expires_raw = int(payload.get("expires_in", 0))
        lifetime_s = expires_raw / 1000.0 if expires_raw > 10_000 else float(expires_raw)
        self._token = token
        self._token_expires_at = now + max(60.0, lifetime_s - 60.0)
        log.info("fiserv: token refreshed (lifetime %.0fs)", lifetime_s)
        return token

    def _efx_header(self) -> str:
        return json.dumps({
            "OrganizationId": self._cfg.org_id,
            "TrnId": str(uuid.uuid4()),
            "Context": {"Channel": "WEB", "ClientAppName": "WEB"},
        })

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        """POST with bearer + EFXHeader. Re-tries once on 401 by refreshing the token."""
        url = f"{self._cfg.host_url}/{path.lstrip('/')}"
        for attempt in (1, 2):
            headers = {
                "Authorization": f"Bearer {self._get_token(force=(attempt == 2))}",
                "Content-Type": "application/json",
                "EFXHeader": self._efx_header(),
            }
            r = self._http.post(url, headers=headers, json=body)
            if r.status_code == 401 and attempt == 1:
                log.warning("fiserv: 401 on %s, retrying with fresh token", path)
                continue
            if r.status_code >= 400:
                raise httpx.HTTPStatusError(
                    f"{r.status_code} from {path}: {r.text[:400]}",
                    request=r.request,
                    response=r,
                )
            return r.json() if r.content else {}
        raise RuntimeError(f"unreachable: exhausted retries on {path}")

    def _resolve_party_ident(self, member_id: str) -> str:
        party = self._cfg.member_party_idents.get(member_id)
        if not party:
            raise KeyError(
                f"no DNA PartyIdent configured for member_id {member_id!r}. "
                f"Set BEEM_{member_id}_PARTY_IDENT in the environment."
            )
        return party

    # ── DNAClient Protocol ──────────────────────────────────────────────────

    def get_member_profile(self, member_id: str) -> dict:
        """Wraps: Get Party By Member Num Org, Get Address."""
        party_ident = self._resolve_party_ident(member_id)
        party_body = {"PartySel": {"PartyKeys": {"PartyIdentType": "MemberNum", "PartyIdent": party_ident}}}
        party_resp = self._post("partyservice/parties/parties/secured", party_body)
        addr_body = {"AddrSel": {"PartyKeys": {"PartyIdentType": "MemberNum", "PartyIdent": party_ident}}}
        addr_resp = self._post("partyacctservice/partyacct/addresses/secured", addr_body)
        return _flatten_member_profile(member_id, party_ident, party_resp, addr_resp)

    def list_accounts(self, member_id: str) -> list[dict]:
        """Wraps: Get Party Account Relationship - ByPerson, Get Multiple Accounts."""
        party_ident = self._resolve_party_ident(member_id)
        rel_body = {"PartyAcctRelSel": {"PartyKeys": {"PartyIdentType": "PersonNum", "PartyIdent": party_ident}}}
        rel = self._post("partyacctrelservice/partyacctrel/partyacctrel/secured", rel_body)
        keys = _extract_acct_keys(rel)
        if not keys:
            return []
        multi_body = {"MultiAcctSel": {"AcctKeys": [{"AcctId": k["AcctId"], "AcctType": k["AcctType"]} for k in keys]}}
        multi = self._post("multiacctservice/acctmgmt/accounts/list/secured", multi_body)
        return _flatten_multi_accounts(member_id, multi)

    def get_account(self, account_id: str) -> dict | None:
        """Wraps: Get Account Details - {DDA|SDA|CDA|LOAN}."""
        try:
            acct_type, acct_id = _decode_account_id(account_id)
        except ValueError as exc:
            log.warning("fiserv: get_account bad id %s: %s", account_id, exc)
            return None
        body = {"AcctSel": {"AcctKeys": {"AcctId": acct_id, "AcctType": acct_type}}}
        try:
            resp = self._post("acctservice/acctmgmt/accounts/secured", body)
        except httpx.HTTPStatusError:
            log.exception("fiserv: get_account failed for %s", account_id)
            return None
        return _flatten_account_details(account_id, acct_type, resp)

    def get_transactions(self, account_id: str, days: int) -> list[dict]:
        """Wraps: Get Account Transaction History - {DDA|SDA|CDA|LOAN}."""
        try:
            acct_type, acct_id = _decode_account_id(account_id)
        except ValueError:
            return []
        # DNA's MaxRecLimit caps the row count; ~10 per day is a generous cap.
        body = {
            "RecCtrlIn": {"MaxRecLimit": max(10, min(days * 10, 250))},
            "AcctTrnSel": {"AcctKeys": {"AcctId": acct_id, "AcctType": acct_type}},
        }
        resp = self._post("accttranservice/acctmgmt/acctTrn/secured", body)
        return _flatten_transactions(resp, days)

    def create_checking_account(
        self,
        member_id: str,
        nickname: str,
        initial_deposit_cad: Decimal | None,
        source_account_id: str | None,
    ) -> dict:
        """TODO: orchestrate Add Account - DDA, Add eAgreement, Add Transfer - One Time,
        Get Account Details - DDA. Blocked until we have a known-good test tenant
        with a real PartyIdent we can write under without leaking into shared trial
        data. See doc/api-mcp-skill-layering.md "Open items" for the per-step rules.
        """
        raise NotImplementedError(
            "FiservDNAClient.create_checking_account is not yet implemented. "
            "Set BEEM_DNA_MODE=mock to exercise the write path against MockDNAClient, "
            "or wait until the live write flow is wired."
        )


# ── response flatteners (pure functions, easy to unit-test) ─────────────────


def _flatten_member_profile(member_id: str, party_ident: str, party_resp: dict, addr_resp: dict) -> dict:
    party_rec = party_resp.get("PartyRec", {}) if isinstance(party_resp, dict) else {}
    party_info = party_rec.get("PartyInfo", party_rec) or {}
    person = party_info.get("PersonInfo", {}) if isinstance(party_info, dict) else {}
    name = person.get("PersonName", {}) if isinstance(person, dict) else {}
    full_name = " ".join(filter(None, [
        name.get("FirstName"), name.get("MiddleName"), name.get("LastName")
    ])).strip() or "Unknown Member"

    # Phone / email: DNA returns them as ContactPoint arrays. Pull first of each kind.
    contacts = person.get("ContactPoint", []) if isinstance(person, dict) else []
    email = next((c.get("Value") for c in contacts if c.get("Type") == "Email"), None)
    phone = next((c.get("Value") for c in contacts if c.get("Type") in ("Phone", "PhoneMobile", "Mobile")), None)

    # Address: take primary from the Get Address response.
    addr_recs = addr_resp.get("AddrRec", []) if isinstance(addr_resp, dict) else []
    if isinstance(addr_recs, dict):
        addr_recs = [addr_recs]
    primary = next((a for a in addr_recs if a.get("AddrUse") == "PRI"), addr_recs[0] if addr_recs else {})
    primary = primary or {}
    address = {
        "line1": primary.get("Addr1") or primary.get("AddrLine1"),
        "city": primary.get("City"),
        "province": primary.get("StateProv"),
        "postal_code": primary.get("PostalCode"),
        "country": primary.get("Country") or (primary.get("CountryCode") or {}).get("CountryCodeValue"),
    }

    return {
        "member_id": member_id,
        "party_ident": party_ident,
        "full_name": full_name,
        "preferred_name": name.get("FirstName"),
        "email": email,
        "phone": phone,
        "address": address,
        "member_since": party_info.get("OpenDt") if isinstance(party_info, dict) else None,
        "branch": party_info.get("OriginatingBranchEnumDesc") if isinstance(party_info, dict) else None,
        "language_preference": (party_info.get("Language") or "en-CA") if isinstance(party_info, dict) else "en-CA",
        "member_type": "Individual",
    }


def _extract_acct_keys(rel_resp: dict) -> list[dict]:
    """Pull the (AcctId, AcctType) pairs out of Get Party Account Relationship - ByPerson."""
    recs = rel_resp.get("PartyAcctRelRec", []) if isinstance(rel_resp, dict) else []
    if isinstance(recs, dict):
        recs = [recs]
    keys: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for rec in recs:
        ak = (rec or {}).get("PartyAcctRelKeys", {}).get("AcctKeys", {})
        acct_id = ak.get("AcctId")
        acct_type = ak.get("AcctType")
        if not acct_id or not acct_type or acct_type not in _DNA_TYPE_TO_DISPLAY:
            continue
        if (acct_type, acct_id) in seen:
            continue
        seen.add((acct_type, acct_id))
        keys.append({"AcctId": acct_id, "AcctType": acct_type})
    return keys


def _flatten_multi_accounts(member_id: str, multi_resp: dict) -> list[dict]:
    recs = multi_resp.get("MultiAcctRec", []) if isinstance(multi_resp, dict) else []
    if isinstance(recs, dict):
        recs = [recs]
    out: list[dict] = []
    for rec in recs:
        keys = rec.get("AcctKeys", {})
        info = rec.get("MultiAcctInfo", {})
        status = info.get("AcctDtlStatus") or rec.get("AcctStatus", {}).get("AcctStatusCode")
        if status != "Active":
            continue
        acct_type = keys.get("AcctType")
        acct_id = keys.get("AcctId")
        if not acct_type or not acct_id or acct_type not in _DNA_TYPE_TO_DISPLAY:
            continue
        bals = info.get("AcctBal", [])
        avail = _first_bal(bals, "Avail") or _first_bal(bals, "AvailCredit")
        ledger = _first_bal(bals, "Ledger") or _first_bal(bals, "Current") or _first_bal(bals, "Principal")
        out.append({
            "account_id": _encode_account_id(acct_type, acct_id),
            "account_id_masked": _mask_account(acct_id),
            "account_type": _DNA_TYPE_TO_DISPLAY[acct_type],
            "nickname": info.get("Nickname") or info.get("Desc") or _DNA_TYPE_TO_DISPLAY[acct_type],
            "currency": "CAD",  # POC normalisation; real client will respect CurCode
            "ledger_balance_cad": str(ledger),
            "available_balance_cad": str(avail),
            "status": "Active",
            "opened_on": info.get("OpenDt"),
        })
    # member_id annotation for parity with MockDNAClient (used by Adjudicator).
    for row in out:
        row.setdefault("member_id", member_id)
    return out


def _flatten_account_details(account_id: str, acct_type: str, resp: dict) -> dict | None:
    rec = resp.get("AcctRec") if isinstance(resp, dict) else None
    if not rec:
        return None
    info = rec.get("DepositAcctInfo") or rec.get("LoanAcctInfo") or {}
    bals = info.get("AcctBal", [])
    avail = _first_bal(bals, "Avail") or _first_bal(bals, "AvailCredit")
    ledger = _first_bal(bals, "Ledger") or _first_bal(bals, "Current") or _first_bal(bals, "Principal")
    return {
        "account_id": account_id,
        # NOTE: Adjudicator expects 'member_id' here. The caller must inject it
        # using its own session — DNA's account-detail call doesn't echo it
        # back as a member id we control. See open items.
        "product_code": info.get("ProductIdent"),
        "account_type": _DNA_TYPE_TO_DISPLAY.get(acct_type, acct_type),
        "nickname": info.get("Nickname") or info.get("Desc"),
        "currency": "CAD",
        "ledger_balance_cad": ledger,
        "available_balance_cad": avail,
        "status": "Active" if info.get("AcctDtlStatus") == "Active" else info.get("AcctDtlStatus") or "Unknown",
        "opened_on": info.get("OpenDt"),
    }


def _flatten_transactions(resp: dict, days: int) -> list[dict]:
    if not isinstance(resp, dict):
        return []
    recs = resp.get("AcctTrnRec", [])
    if isinstance(recs, dict):
        recs = [recs]
    out: list[dict] = []
    for rec in recs:
        info = rec.get("AcctTrnInfo", rec) or {}
        amt = (info.get("CurAmt") or {}).get("Amt")
        if amt is None:
            continue
        amt_dec = Decimal(str(amt))
        out.append({
            "date": (info.get("PostDt") or info.get("EffDt") or "")[:10],
            "description": info.get("Desc") or info.get("TrnDesc") or info.get("TrnType") or "",
            "type": "credit" if amt_dec >= 0 else "debit",
            "amount_cad": str(abs(amt_dec)),
            "running_balance_cad": str(Decimal(str((info.get("RunningBal") or {}).get("Amt", "0")))),
        })
    return out
