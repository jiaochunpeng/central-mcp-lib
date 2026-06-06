---
name: beem-dna
description: Read access to Beem member profile/accounts/transactions plus Adjudicator-gated chequing intent writes against mocked Fiserv DNA. Use in conversational-banking POCs that need realistic member-side data without touching live DNA.
command: uv
args_template: ["--directory", "{server_dir}", "run", "python", "-m", "beem_dna.server"]
required_env:
  - POC_MEMBER_ID
optional_env:
  - BEEM_DNA_MODE
---

# beem-dna

POC MCP server for the Beem Concierge agent. Wraps a small subset of Fiserv DNA APIs around a mock data layer; all writes go through the Adjudicator (deterministic policy engine) and land in an in-memory store that resets on restart.

## Tools

- `get_member_profile` — name, address, contact, member-since, branch, language. No args.
- `list_accounts` — chequing / savings / TFSA / etc. with balances. No args.
- `get_transactions(account_id, days=30)` — transaction history. `days` max 90.
- `submit_intent(intent_type, account_nickname, justification, initial_deposit_cad?, source_account_id?)` — the only write path. Adjudicator validates ownership / balance / duplicates / limits.

## Env vars

- `POC_MEMBER_ID` (required) — which mock member is "signed in" (e.g. `M12345`).
- `BEEM_DNA_MODE` (optional) — `mock` (default) or `live`. `live` requires Fiserv API config (`FISERV_HOST_URL`, `FISERV_ORG_ID`, ...); see `beem_dna/fiserv_dna_client.py` for the full env contract.

## Notes

- All tool responses include an `_api_calls` field listing the underlying Fiserv API names the tool wraps.
- Mock data resets when the server restarts.
- Not multi-tenant; not auth'd; not for real members.
