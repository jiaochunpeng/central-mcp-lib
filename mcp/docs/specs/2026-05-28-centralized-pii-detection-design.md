# Centralized PII Detection & Masking — Design

**Date:** 2026-05-28
**Status:** Draft — awaiting user review
**Author:** Joseph Jiao (with Claude Code)

## Context

PII handling is currently fragmented across three independent places:

| Where | What it does | Tech |
|---|---|---|
| `~/.claude/policy-server/pii_detector.py` + `file_pii_scanner.py` | Text & file PII detection for the Claude Code prompt/Read hooks | **Presidio** + spaCy + custom Canadian recognizers (CA_SIN with Luhn, CA_PASSPORT, CA_OHIP, CA_RAMQ, CA_DRIVER_LICENSE, STREET_ADDRESS) |
| `~/.agents/mcp/crmagent/crmagent/server.py` — `PiiMasker` class | Masking of CRM records during `mask_pii_entity` / `run_crm_copy` | Hand-rolled `re` + `Faker` (STAR / FAKE modes) |
| `~/.agents/mcp/crmagent` — `pii-detector-crm` skill | Per-entity PII column detection (writes `data/pii-fields.md`) | **LLM keyword heuristics** — no Python library |
| `~/.agents/mcp/dba` | Nothing — no PII surface at all | — |

Problems with the status quo:

1. **Three code paths to maintain.** Adding a recognizer means touching `policy-server` only; the CRM skill doesn't benefit. Improving the CRM masker doesn't benefit the hooks.
2. **CRM column detection is non-deterministic.** The skill relies on the LLM to apply keyword/pattern rules — reproducibility suffers, and the same rules already exist in `policy-server` as actual code.
3. **DBA has no PII story.** Cannot identify or mask PII in SQL Server data despite obvious need (sandbox refresh, exports).
4. **`crmagent.PiiMasker` reinvents what `presidio-anonymizer` already does** (less robustly).

Goal: one **centralized PII library** that owns detection, file scanning, column classification, and masking — exposed both as an importable Python package and as a thin MCP server. All three current callers (Claude Code hooks, `crmagent`, `dba`) consume it.

## Goals & Non-goals

**Goals**
- Single source of truth for Presidio configuration, recognizers, and masking strategies
- Deterministic column-level PII detection usable by CRM and DBA skills
- Replace `crmagent.PiiMasker` with the centralized masker (no behavioral regression for existing STAR/FAKE callers)
- Add `dba.mask_pii_table` enabling sandbox-table generation with PII masked
- Keep Claude Code prompt/Read hooks fast (no daemon dependency for v1)

**Non-goals**
- Reversible encryption / key-management masking (deferred)
- HTTP/named-pipe daemon for hook warm-up (deferred — fall back to direct import for v1)
- Cross-database `mask_pii_table` (v1 is same-DB only)
- In-place `UPDATE` masking in DBA (always new-table copy)
- Replacing the `policy-server` rules engine (`policy_engine.py`) — out of scope; only `pii_detector.py` + `file_pii_scanner.py` move
- Multi-language detection (`language="en"` only for v1)

## Architecture

```
~/.agents/mcp/pii/                                    (new — shared lib + MCP server)
├── pii/                                              Python package, importable as `pii`
│   ├── __init__.py                                   Public API re-exports
│   ├── detector.py                                   scan_pii(text), contains_pii(text)
│   ├── file_scanner.py                               scan_file(path) — CSV/Excel/JSON/PDF/image dispatch
│   ├── classifier.py                                 classify_column(name, samples) — heuristic + Presidio
│   ├── masker.py                                     mask(value, entity_type, mode), mask_record(record, fields)
│   ├── modes.py                                      MaskMode enum + default per-entity mode mapping
│   ├── exceptions.py                                 PiiEngineError, PiiOptionalDepMissing, PiiMaskingError
│   └── recognizers/
│       ├── __init__.py                               register_custom_recognizers(engine)
│       ├── ca.py                                     CA_SIN, CA_PASSPORT, CA_OHIP, CA_RAMQ, CA_DRIVER_LICENSE
│       └── street.py                                 STREET_ADDRESS
├── server.py                                         Thin FastMCP wrapper
├── pyproject.toml                                    Required: presidio-analyzer, presidio-anonymizer,
│                                                     presidio-structured, pandas, Faker, mcp, spacy
│                                                     Optional [pdf]: pdfminer.six
│                                                     Optional [image]: presidio-image-redactor, Pillow
├── SERVER.md                                         Standard central-MCP-lib server doc
└── tests/
    ├── fixtures/                                     CSV/JSON/PDF/PNG sample files
    ├── test_detector.py
    ├── test_file_scanner.py
    ├── test_classifier.py
    ├── test_masker.py
    └── test_engine_cache.py
```

**Consumer wiring (all via uv path deps):**

| Consumer | pyproject.toml change | Import / usage |
|---|---|---|
| `~/.agents/mcp/crmagent/` | `[tool.uv.sources] pii = { path = "../pii", editable = true }` | `import pii` in `PiiMasker` replacement |
| `~/.agents/mcp/dba/` | Same as above | `import pii` in new `mask_pii_table` tool |
| `~/.claude/policy-server/` | No pyproject — hooks add `~/.agents/mcp/pii/` to `sys.path` at import time | `import pii` in `prompt_pii_hook.py`, `read_pii_hook.py` |

**Why direct import for hooks (not MCP):** MCP servers run per-session via stdio; hooks fire as ephemeral processes outside any session. Reaching the running MCP server would require a separate HTTP/pipe transport. For v1 we keep the existing pattern (fresh Python process per hook), accepting the ~1-3 second Presidio cold-start that already exists today. If hook latency becomes a real complaint, add an HTTP mode to `server.py` without re-architecting.

## Public API — `pii` package

### `pii.detector`

```python
def scan_pii(text: str, score_threshold: float = 0.4) -> list[Finding]
def contains_pii(text: str, score_threshold: float = 0.4) -> bool

Finding = TypedDict("Finding", {
    "entity_type": str,        # "EMAIL_ADDRESS", "CA_SIN", ...
    "start": int,
    "end": int,
    "score": float,
    "snippet": str,
})
```

- **Single always-on entity set**: every Presidio default + every CA recognizer + `STREET_ADDRESS`.
- Callers filter findings *after* the call if they don't want to act on certain types (e.g., the prompt hook ignores `PERSON`, `PHONE_NUMBER`, `LOCATION`).
- `lru_cache(maxsize=1)` on the analyzer engine — one spaCy load per process.
- Threshold defaults to `0.4` (matches current `policy-server` setting); env override via `PII_SCORE_THRESHOLD`.

### `pii.file_scanner`

```python
def scan_file(path: str | Path) -> list[Finding]
```

Ported almost verbatim from `policy-server/file_pii_scanner.py`. Dispatch by extension:

| Extension | Backend |
|---|---|
| `.csv`, `.tsv` | `presidio-structured` + pandas |
| `.xlsx`, `.xls`, `.xlsm` | `presidio-structured` + pandas (per-sheet) |
| `.json`, `.jsonl`, `.ndjson` | `presidio-structured` + json |
| `.pdf` | `pdfminer.six` → `scan_pii(text)` |
| `.png`, `.jpg`, `.tif`, `.bmp`, `.gif` | `presidio-image-redactor` (Tesseract OCR + analyzer) |
| (other) | UTF-8 text read → `scan_pii(text)` |

Optional dep missing → `[]` + stderr warning (doesn't crash). Binary files (`.exe`, `.zip`, …) → `[]` without read attempt.

### `pii.classifier`

```python
def classify_column(
    column_name: str,
    samples: list[str],
    min_sample_match_ratio: float = 0.5,
) -> ColumnVerdict

ColumnVerdict = TypedDict("ColumnVerdict", {
    "is_pii": bool,
    "entity_type": str | None,         # most-likely type if is_pii else None
    "confidence": float,               # 0.0 - 1.0
    "reasons": list[str],              # human-readable explanations
})
```

**Logic:**

1. **Column-name signal**: regex over a curated keyword list per entity type (e.g., `email|mail`, `phone|tel|mobile|fax`, `ssn|sin|tax_id`, `firstname|lastname|name`, `address|street|postal|zip`, `creditcard|cardnumber|bankaccount`, `passport|driverlicense|nationalid`, `password|secret|token`). Produces a candidate entity_type or `None`.
2. **Sample-value signal**: for each sample, run `scan_pii(sample)`. Aggregate findings → most-common entity_type, fraction of samples that produced a finding.
3. **Verdict**:
   - Both signals agree → `is_pii=True`, confidence = max
   - Name suggests PII but ≥`min_sample_match_ratio` samples confirm → `is_pii=True`
   - Name suggests PII but samples don't → `is_pii=False` (false-positive guard, e.g., a `name` column actually holding product SKUs)
   - Name doesn't match but ≥`min_sample_match_ratio` samples produce high-score (>0.7) Presidio findings → `is_pii=True` (catches misnamed columns)
   - Otherwise → `is_pii=False`

### `pii.masker`

```python
class MaskMode(Enum):
    STAR = "star"
    FAKE = "fake"
    HASH = "hash"
    REDACT = "redact"

def mask(value: str, entity_type: str, mode: MaskMode | None = None) -> str
def mask_record(record: dict, fields: list[tuple[str, MaskMode]]) -> dict
```

- `mode=None` → look up `DEFAULT_MODE_BY_ENTITY` (see below)
- `STAR` — shape-preserving partial reveal (current `PiiMasker._mask_star` logic)
- `FAKE` — `Faker`, seeded by `hash(value)` for determinism
- `HASH` — SHA-256, first 16 hex chars
- `REDACT` — empty string
- Unknown entity_type → fall back to `STAR`, log warning

**`DEFAULT_MODE_BY_ENTITY` (overridable per call):**

| Entity types | Default mode | Rationale |
|---|---|---|
| `EMAIL_ADDRESS`, `PHONE_NUMBER`, `STREET_ADDRESS`, `PERSON`, `LOCATION` | `STAR` | Recognizable shape for QA; not high-sensitivity |
| `US_SSN`, `CA_SIN`, `CREDIT_CARD`, `US_BANK_NUMBER`, `IBAN_CODE` | `REDACT` | Financial identifiers — never reveal even partial |
| `US_PASSPORT`, `CA_PASSPORT`, `US_DRIVER_LICENSE`, `CA_DRIVER_LICENSE`, `CA_OHIP`, `CA_RAMQ`, `MEDICAL_LICENSE` | `REDACT` | Government / medical IDs |
| `IP_ADDRESS`, `CRYPTO` | `HASH` | Useful for joinability without exposure |

## MCP server tools — `pii` (server.py)

| Tool | Signature | Purpose |
|---|---|---|
| `scan_pii(text: str)` | `→ list[Finding]` | Text detection |
| `contains_pii(text: str)` | `→ bool` | Boolean fast-path |
| `scan_file(path: str)` | `→ list[Finding]` | File detection (delegated by extension) |
| `classify_column(name: str, samples: list[str])` | `→ ColumnVerdict` | Column-level PII classification — used by CRM/DBA skills |
| `mask(value: str, entity_type: str, mode: str = "")` | `→ str` | Single-value masking |

All tools are thin wrappers delegating to the package — no logic lives in `server.py`.

## Data flows

### Flow 1 — Claude Code prompt/Read hook (migration)

```
UserPromptSubmit / PreToolUse(Read)
  → prompt_pii_hook.py / read_pii_hook.py  (Python process, fresh per invocation)
  → sys.path += ~/.agents/mcp/pii  →  import pii
  → pii.scan_pii(text)  /  pii.scan_file(path)
  → findings non-empty? → tkinter Yes/No modal → log decision → exit 0 or 2
```

**Caller-side filter**: hooks discard `PERSON`, `PHONE_NUMBER`, `LOCATION` findings before deciding whether to prompt (matches today's `_ENFORCED_ENTITIES` list).

**Behavior unchanged**: same modal, same log format, same `pii-hook-disabled-projects.txt` honored.

### Flow 2 — CRM PII detection skill (rewritten)

```
Skill (pii-detector-crm):
  1. crmagent.list_entities()
  2. For each entity:
     crmagent.get_entity_metadata(entity)               → attributes
     crmagent.query_records(entity, top=5)              → samples
     For each attribute:
        pii.classify_column(attr_name, sample_values)   → verdict
        If verdict.is_pii:
           append "- {entity}:{attr}" to results
  3. Write data/pii-fields.md
```

LLM-based keyword/pattern reasoning is **removed** from the skill. The skill becomes a thin orchestrator; deterministic classification lives in `pii.classifier`.

### Flow 3 — DBA PII detection skill (new — `pii-detector-dba`)

```
Skill (pii-detector-dba):
  1. dba.query("SELECT table_schema, table_name FROM INFORMATION_SCHEMA.TABLES WHERE table_type = 'BASE TABLE'")
  2. For each table:
     dba.query("SELECT TOP 5 * FROM [schema].[table]")  → samples
     For each column:
        pii.classify_column(col_name, sample_values)    → verdict
        If verdict.is_pii:
           append "- {schema}.{table}:{column}" to results
  3. Write data/pii-columns.md
```

No new `dba` MCP tools needed for detection — skill drives via existing `dba.query` + central `pii` server.

### Flow 4 — CRM masking during copy (migration)

```
crmagent.mask_pii_entity(entity, mode):
  1. Load data/pii-fields.md → fields for entity
  2. crmagent.query_records(entity, select=[pk, *pii_fields])
  3. For each record:
     fields_with_modes = [(f, MaskMode[mode]) for f in pii_fields]
     masked = pii.mask_record(record, fields_with_modes)
     crmagent.update_record(entity, id, masked)   (batched via existing UpsertMultipleBuilder)
  4. Return summary
```

`crmagent/server.py:441 class PiiMasker` is **deleted**. Outer orchestration (`.md` loading, batch updates, `systemuser.internalemailaddress` preservation, error handling) stays on the `crmagent` side because it's CRM-specific.

### Flow 5 — DBA table masking via new-table creation (new tool)

```
dba.mask_pii_table(source_table, target_table=None, mode_overrides=None, if_exists="error"):
  1. Load data/pii-columns.md → pii columns for source_table
  2. Read INFORMATION_SCHEMA.COLUMNS for source schema
  3. target = target_table or f"{source}_masked"
  4. CREATE TABLE target (same columns, types, nullability, identity)
  5. SELECT * FROM source in batches of 1000:
     For each row:
        masked = pii.mask_record(row, pii_columns_with_modes)
     INSERT INTO target VALUES (...)   (parameterized, batched)
  6. Return {source, target, rows_copied, columns_masked, mode_per_column}
```

**Safety invariants:**

- Source table is **read-only** — never `UPDATE` against source
- `if_exists="error"` is default — no silent overwrites
- `if_exists="drop"` requires explicit user confirmation (gated like `truncate_target`)
- Identity columns copy source values (preserves downstream FK joinability)
- Indexes / triggers / FKs / defaults / check constraints on target: **not copied** (flat copy for sandbox)
- Same-DB only for v1
- Mid-copy failure: target left partial (single-statement transactions per batch); summary reports `rows_copied` before failure

## Configuration files

| File | Owner | Format |
|---|---|---|
| `data/pii-fields.md` | CRM consumers | One line per PII field: `- {entity}:{attribute}` |
| `data/pii-columns.md` | DBA consumers | One line per PII column: `- {schema}.{table}:{column}` |

Both formats are **detection output only** — they do not encode mask mode. Mode is determined at mask-time:
1. Per-call `mode_overrides` dict if supplied (highest precedence)
2. `DEFAULT_MODE_BY_ENTITY` mapping in `pii.modes`
3. STAR fallback if entity_type unknown

Rationale: detection runs more often than masking; keeping the file shape minimal keeps re-runs idempotent and merge-friendly.

## Error handling

### Lib level — typed exceptions, fail-fast on infra errors

| Failure | Behavior |
|---|---|
| Presidio import fails at module load | `raise PiiEngineError("presidio-analyzer not installed")` |
| spaCy model missing on first engine construction | `raise PiiEngineError("run: python -m spacy download en_core_web_lg")` |
| Optional dep missing (`pdfminer` for PDF, `presidio-image-redactor`/`Pillow` for images) | `scan_file` for that extension returns `[]` + stderr warning; doesn't raise. CSV/Excel/JSON/text are core. |
| `mask()` called with unknown entity_type | Fall through to STAR; log warning |
| Encoder/I/O error inside a scanner | Caught inside scanner; return `[]`; log to stderr |

### Hook level — fail-open (matches today)

| Failure | Behavior |
|---|---|
| Malformed JSON from Claude Code | stderr, exit 0 |
| Lib import fails / `scan_pii` raises | stderr, exit 0 |
| Tk unavailable / no display | `ask_user` returns `False` → exit 2 (cancel) |

### `crmagent.mask_pii_entity` / `run_crm_copy` — fail-closed for masking

| Failure | Behavior |
|---|---|
| `data/pii-fields.md` missing | Refuse: `"Run pii-detector-crm skill first"` |
| `pii.mask` raises on a value | Log record id + field; **skip the record entirely**; report in summary `failed_records` |
| Batch update API error | Surface to caller; existing retry logic applies |

### `dba.mask_pii_table` — fail-closed and surface partial state

| Failure | Behavior |
|---|---|
| `data/pii-columns.md` missing | Refuse: `"Run pii-detector-dba skill first"` |
| Source table missing | Refuse with clear error |
| Target exists and `if_exists="error"` | Refuse — no side effects |
| Mid-copy failure | Target left partial; error reports `"copied N / M rows before failing on row N+1"`; no auto-rollback (would hold locks too long); user drops and retries |
| Schema introspection fails | Refuse — never fabricate a schema |

## Testing

### Unit tests (in `~/.agents/mcp/pii/tests/`)

| Module | Coverage |
|---|---|
| `test_detector.py` | Each entity type — positive sample + negative sample. CA_SIN Luhn (valid accepts, random 9-digits rejects). CA_PASSPORT context boost (matches with "passport" nearby, not without). STREET_ADDRESS matches "147 Macara Cres", rejects "Ottawa". |
| `test_file_scanner.py` | Fixtures for CSV, Excel, JSON, JSONL, PDF, PNG. Verify dispatch by extension; verify graceful empty when optional dep monkey-patched out. |
| `test_classifier.py` | Truth table — name matches + samples confirm; name matches but samples don't; name doesn't match but samples do; neither matches. |
| `test_masker.py` | STAR shape preservation; FAKE determinism (same input → same output); HASH stability + length; REDACT empty output; unknown entity_type → STAR fallback. |
| `test_engine_cache.py` | `lru_cache` returns same engine across calls; second call doesn't reload spaCy. |

### Integration tests (gated behind `pytest -m integration`)

| Test | Verification |
|---|---|
| `test_mcp_server_e2e.py` | Spawn `pii` MCP server via stdio; call each tool; verify response shape. |
| `test_hook_smoke.py` | Run `prompt_pii_hook.py` in subprocess with stdin JSON, mock tk; verify exit codes (0 = no PII, 2 = cancelled). |

### Consumer-side tests

| Consumer | Test |
|---|---|
| `crmagent` | `test_pii_masker_replacement.py` — feed identical inputs to old `PiiMasker` and new `pii.mask_record`; assert STAR-mode output equivalence (migration regression guard). Delete once `PiiMasker` is gone. |
| `dba` | `test_mask_pii_table.py` — against temp DB (SQLite or test-tier SQL Server); 3-column table (1 PII, 2 normal); run `mask_pii_table`; verify target exists with same schema, PII column masked, non-PII intact. |

### Manual verification — required before each migration step lands

1. **Lib alone**: `python -m pii.detector "test@example.com John Smith 415-555-0123"` produces expected findings.
2. **After hook migration**: submit a prompt containing an email → tkinter modal appears; cancel → exit 2; accept → log entry written.
3. **After crmagent migration**: run `mask_pii_entity` on one test contact in a **sandbox CRM** (never Production-UAT/Production); verify masked output.
4. **After dba migration**: run `mask_pii_table` on a small test table in a **sandbox DB**; verify target contents.

## Migration plan (phased — each phase is independently shippable)

| Phase | Scope | Verification gate |
|---|---|---|
| **P1: Lib + MCP server stand-up** | Create `~/.agents/mcp/pii/`; port `pii_detector.py` and `file_scanner.py`; implement `classifier.py` + `masker.py`; full unit-test pass | All `tests/test_*.py` green |
| **P2: Hook migration** | Update `prompt_pii_hook.py` and `read_pii_hook.py` to `import pii` from new path | Manual verification step 2 |
| **P3: crmagent migration** | Add `pii` uv path dep; delete `PiiMasker` class; route `mask_pii_entity` / `mask_pii_all` / `run_crm_copy` to `pii.mask_record`; rewrite `pii-detector-crm` skill | `test_pii_masker_replacement.py` green; manual step 3 |
| **P4: DBA integration** | Add `pii` uv path dep to `dba`; implement `mask_pii_table`; write `pii-detector-dba` skill | `test_mask_pii_table.py` green; manual step 4 |
| **P5: Cleanup** | Delete `~/.claude/policy-server/pii_detector.py`, `file_pii_scanner.py`; keep `policy_engine.py`, `enforcement_hook.py`, `mcp_server.py` (those serve the non-PII rules engine) | Greps for old imports return no matches |

P2/P3/P4 can run in parallel after P1 lands.

## Open questions for review

1. **Spec location**: filed under `~/.agents/mcp/docs/specs/` to match existing convention. Move if preferred.
2. **spaCy model**: defaulting to `en_core_web_lg` (Presidio's recommended). Confirm — `_sm` is faster but less accurate; `_lg` is what `policy-server` implicitly uses today.
3. **`pii-detector-dba` skill ownership**: the skill file goes into `~/.agents/skills/` (global) or per-project `.claude/skills/`? Current `pii-detector-crm` is per-project (lives in `my-crm-agent/.claude/skills/`).
