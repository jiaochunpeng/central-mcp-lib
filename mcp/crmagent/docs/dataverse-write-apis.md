# Dataverse Web API — Create / Update / Upsert APIs

A reference comparison of the three tiers of write APIs in the Dataverse (Dynamics 365)
Web API — **single-record**, **batch (`$batch`)**, and **bulk (`*Multiple`)** — and how to
choose between them. Sourced from Microsoft Learn (Power Apps developer docs).

> This doc backs the `crmagent` MCP write-tools that expose a `method` selector
> (`single` / `batch` / `bulk`). The docstrings on those tools summarize the trade-offs
> captured here.

---

## Tier 1 — Single-record operations

One HTTP request = one record. The basic OData verbs against an entity set.

| Operation       | HTTP    | URL                                  | Key headers      | Success status |
|-----------------|---------|--------------------------------------|------------------|----------------|
| Insert / Create | `POST`  | `/api/data/v9.2/accounts`            | —                | `204 No Content` + `OData-EntityId` header (or `201 Created` + body with `Prefer: return=representation`) |
| Update          | `PATCH` | `/api/data/v9.2/accounts(<guid>)`    | `If-Match: *`    | `204 No Content` |
| Upsert          | `PATCH` | `/api/data/v9.2/accounts(<altkey>)`  | *(none)*         | `204 No Content` |

The single `PATCH` verb does **both** update and upsert — the conditional headers decide which:

| Header on `PATCH`   | Behavior |
|---------------------|----------|
| *(no header)*       | **Upsert** — update if exists, create if not |
| `If-Match: *`       | **Update only** — `404 Not Found` if the record doesn't exist (prevents accidental create) |
| `If-None-Match: *`  | **Create only** — blocks the update path (prevents accidental update) |

Notes:
- **Insert** supports *deep insert* (create related records in one atomic `POST`) and
  `@odata.bind` to associate to existing records.
- **Update**: only include columns you're changing — sending unchanged values still fires
  update events / auditing.
- **Upsert** is meant for **integration** scenarios and is normally keyed on an **alternate
  key**. There's a performance penalty vs. a plain `Create`; if you know the record is new, use `POST`.

---

## Tier 2 — Batch (`$batch`)

A **container**, not a new verb. Bundle many Tier-1 operations into one HTTP request.

| Aspect          | Detail |
|-----------------|--------|
| Request         | `POST /api/data/v9.2/$batch`, `Content-Type: multipart/mixed; boundary="batch_..."` |
| Contents        | Up to **1,000** individual requests (`POST`/`PATCH`/`DELETE`/`GET`); can mix entity types; cannot nest batches |
| Order           | Executed **sequentially** server-side; responses returned in request order |
| Transactions    | **Change sets** group operations as **atomic** (all-or-nothing rollback). `GET` not allowed inside a change set |
| Error handling  | Per-operation results; `ContinueOnError` option; can stop on first error |
| SDK equivalent  | `ExecuteMultiple` (non-transactional) / `ExecuteTransaction` (change set) |

What it buys: fewer round-trips over the wire. Each operation still runs individually on the
server, so there's **no per-operation throughput gain** — the win is reduced network overhead.
Line endings in the payload must be CRLF.

---

## Tier 3 — Bulk (`*Multiple`) — highest throughput

Dedicated Web API **actions** taking an array of same-type records (`Targets`), optimized
end-to-end for throughput.

| Action            | Purpose                              | Notes |
|-------------------|--------------------------------------|-------|
| `CreateMultiple`  | Insert many records of one type      | |
| `UpdateMultiple`  | Update many records of one type      | Allows duplicate keys in payload |
| `UpsertMultiple`  | Create-or-update many of one type    | Returns `204 NoContent` (no body); must set `@odata.type` per item; **rejects** duplicate primary/alternate keys in `Targets` |
| `DeleteMultiple`  | Delete many                          | **Elastic tables only** |

Limitations on **standard tables**:
1. **Not available on all tables.** Every *custom* table supports them, but core tables like
   `account`/`contact` may not. Verify per-table:
   ```http
   GET /api/data/v9.2/sdkmessagefilters?$select=sdkmessagefilterid
       &$filter=sdkmessageid/name eq @message and primaryobjecttypecode eq @table
       &@message='CreateMultiple'&@table='contact'
   ```
   Empty array = not supported. `UpsertMultiple` is available wherever both `CreateMultiple`
   **and** `UpdateMultiple` are.
2. **All-or-nothing.** Any single bad record fails the entire operation — pre-validate data.
3. **Not usable in plug-ins** — external client applications only.
4. **Elastic tables** differ: all four supported, operations can partially succeed, and you get
   per-record status with `Prefer: odata.include-annotations="*"`.

---

## Side-by-side comparison

|                         | Single record           | `$batch`                          | `*Multiple` (bulk)              |
|-------------------------|-------------------------|-----------------------------------|---------------------------------|
| Records per request     | 1                       | up to 1,000 (mixed types)         | many, **same type only**        |
| Create / Insert         | `POST`                  | `POST` items                      | `CreateMultiple`                |
| Update                  | `PATCH` + `If-Match:*`  | `PATCH` items                     | `UpdateMultiple`                |
| Upsert                  | `PATCH` (no `If-Match`) | `PATCH` items                     | `UpsertMultiple`                |
| Delete                  | `DELETE`                | `DELETE` items                    | `DeleteMultiple` (elastic only) |
| Server-side efficiency  | baseline                | same as single (fewer round-trips)| **highest throughput**          |
| Transaction support     | per record              | ✅ via change sets (atomic)        | ❌ (all-or-nothing failure)      |
| Partial success info    | n/a                     | ✅ (`ContinueOnError`)             | ❌ standard / ✅ elastic          |
| Table availability      | all tables              | all tables                        | custom + *some* standard; NOT all |
| Usable in plug-ins      | ✅                       | ✅                                 | ❌ (external clients only)       |
| SDK equivalent          | `Create`/`Update`/`Upsert` | `ExecuteMultiple`/`ExecuteTransaction` | `CreateMultipleRequest` etc. |

### How to choose
- **A few records, or need transactional grouping** → `$batch` (change sets for atomicity).
- **Loading thousands/millions, throughput is the goal** → `*Multiple`, **if the table supports
  it** and data is clean. Otherwise fall back to `$batch`.
- **Don't know if a record exists** (integration/sync) → **Upsert** (single or `UpsertMultiple`),
  keyed on an alternate key.
- **You're sure it's new** → plain `Create` (`POST` / `CreateMultiple`) — avoids the upsert penalty.
- Both `$batch` and `*Multiple` scale further with **parallel requests**, but only up to the
  service-protection ceiling — see next section.

---

## Service protection limits & scaling throughput

Service Protection API limits (distinct from 24-hour *entitlement* limits) govern how fast you
can push writes. They're enforced **per authenticated user (= app registration / `client_id`),
per web server, over a 5-minute sliding window** (Microsoft Learn, *Service protection API limits*):

| Facet | Limit (per user, per web server, per 5 min) |
|-------|---------------------------------------------|
| Number of requests | **6,000** |
| Combined execution time | **1,200 s (20 min)** |
| Concurrent requests | **52** |

Exceeding any facet → `429 Too Many Requests` with a `Retry-After` header. **Honor it** (the
crmagent lib / the local loader retry on `Retry-After`). Key facts that drive the strategy:

- **Per user / per app ID.** Every request from one service principal shares *one* budget,
  **regardless of which entity/table** — running different entities in parallel under the same SP
  does **not** give separate budgets.
- **Execution time is usually the real ceiling** for bulk loads. Bundling into `*Multiple`/`$batch`
  cuts the request *count* but server-side execution time still accrues; heavy plug-ins / sync
  workflows on the target table burn it fast.
- **Per web server**, and most non-trial environments have several (scaling with licenses); the
  platform load-balances, so effective capacity is higher than a single server's numbers — but you
  don't control distribution.
- A measured "N records/sec" is *that entity's plug-in cost*, **not** a platform cap. Think in
  **execution-seconds + concurrency per SP per 5 min**.

### Levers to improve execution time (least → most effort)

1. **Per-request business-logic bypass** — `MSCRM.BypassBusinessLogicExecution: CustomSync,CustomAsync`
   (caller needs `prvBypassCustomBusinessLogic`). Cuts per-request execution time → stretches the
   1,200 s budget. Biggest single-SP win; scoped to your requests, no environment change.
2. **Tune batch size + parallelism.** Keep each bulk request under the ~4-min per-request execution
   cap (≈300 records for a plug-in-heavy table like `contact`), keep concurrency under 52, and ramp
   up until you see 429s, then hold (per MS guidance — minimizes `Retry-After`).
3. **Multiple service principals — horizontal scaling of the budget.** This is *the* way to raise
   the ceiling. Each app registration is a **separate user** to service protection → its own
   independent 6,000-req / 1,200 s-exec / 52-concurrent budget. N SPs ≈ **N× budget** until a
   downstream resource (SQL, plug-in external calls) or web-server tier saturates.

### Multi-service-principal setup

1. Register **N Azure AD app registrations** (e.g. `crm-loader-1` … `crm-loader-N`). Create an
   **application user** for each in Dataverse with the required security role(s) — and
   `prvBypassCustomBusinessLogic` if you bypass plug-ins.
2. Add each as a profile in **`crm-profiles.ini` (this directory)** — `[CRM UAT 1]`, `[CRM UAT 2]`,
   … each with its own `client_id` / `client_secret`, sharing `tenant_id` / `crm_url`. Secrets stay
   here at the MCP-lib level with a locked ACL — **never in a project tree**.
3. **Shard the work** across the profiles:
   - *Batch sharding* (best for one slow entity like `contact`): split that entity's batches
     round-robin across N connections, each with its own thread pool. Combined concurrency =
     Σ per-SP parallelism (each SP < 52); combined budget = N × (6,000 req / 1,200 s exec).
   - *Entity sharding*: assign independent entities (same FK-dependency tier) to different SPs.
4. Each SP honors **its own** `Retry-After` independently.

Caveats: more SPs = more total platform load (coordinate with admins; don't starve interactive
users); the real bottleneck often becomes downstream (SQL / external plug-in calls) before the API
limits; and 24-hour **entitlement** limits are separate and per-license — large migrations may also
need capacity add-ons.

> **Status in this repo:** the local loader (`dna-to-crm-inhouse/local-python`) currently uses a
> single profile with lever 1 (bypass) + lever 2 (batch/parallel tuning). Lever 3 (multi-SP
> sharding) is a planned enhancement — it needs the extra app registrations provisioned first.

---

## Environment findings — CRM UAT (`https://iscuuat.crm3.dynamics.com`)

Bulk-API availability checked via `sdkmessagefilters` on 2026-05-26:

| Entity        | `CreateMultiple` | `UpdateMultiple` | `UpsertMultiple` (implied) | Verdict |
|---------------|------------------|------------------|----------------------------|---------|
| `contact`     | ✅ supported      | ✅ supported      | ✅ supported                | Bulk APIs available |
| `systemuser`  | ❌ not supported  | ❌ not supported  | ❌ not supported            | Use `$batch` instead |

Practical notes for UAT:
- `contact` supports `UpsertMultiple`, but its `vrp_supercif` alternate-key index is currently
  in `Failed` status — key-based upserts on `vrp_supercif` won't work reliably until reactivated.
- `systemuser` has no `*Multiple` support → bulk user syncs must use `$batch` with `PATCH`
  upsert items.
- **Client-generated primary-key GUIDs are accepted** (verified end-to-end on `contact`, 2026-05-27).
  Setting the primary-id attribute (e.g. `contactid`) lets you upsert/bind by GUID and **sidestep
  the failed `vrp_supercif` alt-key index entirely**. Bulk `UpsertMultiple` identifies the record by
  the primary-id attribute in the body — do **not** also send a bare-GUID `@odata.id` (rejected with
  `0x80060890`). GUIDs must be random (uuid4); Dataverse stores PKs in telemetry, so don't derive
  them from member/person numbers.
- **The configured service principal holds `prvBypassCustomBusinessLogic`**, so
  `MSCRM.BypassBusinessLogicExecution: CustomSync,CustomAsync` works for bulk loads (skips *custom*
  plug-ins; Microsoft system logic and sync workflows still run).

---

## References (Microsoft Learn)

- Create a table row using the Web API
- Update and delete table rows by using the Web API
- Use Upsert to Create or Update a record
- Execute batch operations by using the Web API
- Use bulk operation messages
- Optimize performance for bulk operations
- Service protection API limits (`https://learn.microsoft.com/power-apps/developer/data-platform/api-limits`)
- Send parallel requests (degree-of-parallelism header)
