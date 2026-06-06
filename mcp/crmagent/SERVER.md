---
name: crmagent
description: Dynamics 365 CRM tools — connection profiles, entity/metadata browsing, OData query, CRUD, PII detection/masking, CRM-to-CRM copy. Use in projects that need to query, modify, or copy data in a Dynamics 365 CRM tenant.
command: uv
args_template: ["--directory", "{server_dir}", "run", "python", "-m", "crmagent.server"]
optional_env:
  - CRM_PROFILES_FILE
  - CRM_ACTIVE_PROFILE
  - CRM_TENANT_ID
  - CRM_CLIENT_ID
  - CRM_CLIENT_SECRET
  - CRM_URL
---

# crmagent

MCP server for Dynamics 365 CRM. Talks Web API via OData, supports multi-profile connections, and ships PII-masking + CRM-to-CRM copy tooling.

## Tools (25)

**Profiles:** `list_crm_profiles`, `register_crm_profile`, `remove_crm_profile`, `connect_crm_profile`, `get_active_profile`
**Metadata:** `list_entities`, `get_entity_metadata`, `get_entity_keys`, `get_custom_entities_metadata`
**Alt keys:** `create_alternate_key`, `reactivate_alternate_key`, `delete_alternate_key`
**CRUD/Query:** `query_records`, `create_record`, `update_record`, `write_records`
**Data:** `get_crm_notes`, `get_crm_emails`, `get_crm_phonecalls`, `get_crm_phonecalls_transcript`, `load_crm_phonecalls_transcript_from_csv`
**PII:** `mask_pii_entity`, `mask_pii_all`
**Copy:** `run_crm_copy`, `truncate_target`

## PII masking on read (server-side)

`query_records` and the `get_crm_*` / transcript tools take **`mask_pii: bool = True`**.
By default they mask PII *inside this server's process* before returning — so raw member
PII never reaches the model. Determination + masking are delegated to the central `pii`
lib (`redact_records` auto-classifies columns and span-redacts free text; system/audit
columns in `_CRM_SYSTEM_FIELDS` are preserved). Masking is **fail-closed**: if it errors,
the data is withheld, never returned raw.

Set `mask_pii=False` to get raw PII — this is gated by the policy server's
`mcp_mask_guard_hook.py`, which forces an interactive approval prompt and audits the call.
Full pattern: `~/.claude/agentic-guardrails.md`.

## Config

The server reads connection profiles from an INI file. Default location is **alongside the server itself** (`<lib-root>/crm-profiles.ini`), so one machine-wide file is shared across every project that uses this MCP server — secrets never live in any project tree. Override with `CRM_PROFILES_FILE` (absolute or relative path) if you need a different location.

Active profile is selected by the `CRM_ACTIVE_PROFILE` env var or by calling `connect_crm_profile(<name>)` at session start. If no profile is active and no `CRM_*` fallback env vars are set, the server raises a clear AuthError on the first request.

**Scaling throughput:** service-protection limits are enforced *per app registration* (`client_id`), so registering several app users and adding them as multiple profiles here (`[CRM UAT 1]`, `[CRM UAT 2]`, …) gives each its own independent request / execution-time / concurrency budget — shard a bulk load across them to go faster. Limits and the multi-service-principal design are in `docs/dataverse-write-apis.md` § *Service protection limits & scaling throughput*.

**Hardcoded secrets removed in central-lib migration (2026-05-25).** The previous fallback to embedded Production-UAT credentials is gone. To restore the old behavior in a project, populate `CRM_TENANT_ID` / `CRM_CLIENT_ID` / `CRM_CLIENT_SECRET` / `CRM_URL` in `.mcp.json`'s env block (or via the shell / .env).

## Write tiers

`write_records` is the unified create/update/upsert tool. A `method` parameter picks how the
write is sent — `single` (one request per row), `batch` (atomic OData `$batch` change set,
auto-chunked at 1000), `bulk` (the high-throughput `*Multiple` actions), or `auto` (1 row →
single; otherwise bulk if the table supports the relevant `*Multiple` message, else batch).
`bulk` is verified against `sdkmessagefilters` and errors clearly on unsupported tables (e.g.
`systemuser`). The older `create_record` / `update_record` tools remain for single-row use and
are still referenced by the skills and project `CLAUDE.md`. Full comparison of the three tiers:
`docs/dataverse-write-apis.md`.

## Notes

- All CRM responses are OData JSON.
- Destructive tools (`update_record`, `mask_pii_entity`, `mask_pii_all`, `run_crm_copy`, `truncate_target`) should be gated by the caller — Claude Code's permission system should prompt before each.
- **Schema-changing tools** (`create_alternate_key`, `reactivate_alternate_key`, `delete_alternate_key`) mutate entity metadata. `create_alternate_key` builds a UNIQUE index asynchronously — it lands in `EntityKeyIndexStatus='Failed'` if the key column has duplicate non-null values, so check for duplicates first. These are also gated by the caller's permission system.
