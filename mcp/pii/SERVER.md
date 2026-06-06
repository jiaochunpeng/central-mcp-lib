---
name: pii
description: Centralized PII detection, file scanning, column classification, and value masking. Wraps Microsoft Presidio + custom Canadian recognizers (SIN, passport, OHIP, RAMQ, DL) + STREET_ADDRESS.
---

# pii — MCP server

Single source of truth for PII operations across `crmagent`, `dba`, and the Claude Code policy-server hooks.

## Tools

| Tool | Purpose |
|---|---|
| `scan_pii(text)` | Return PII findings in free text |
| `contains_pii(text)` | Boolean fast-path |
| `scan_file(path)` | File detection — CSV/Excel/JSON/PDF/image/text dispatch |
| `classify_column(name, samples)` | Column-level PII classification (heuristic + Presidio) |
| `mask(value, entity_type, mode)` | Single-value masking (star/fake/hash/redact) |

## Python API

Consumers using uv path deps can `import pii` directly:

```python
import pii

pii.scan_pii("Email john@example.com")
pii.classify_column("emailaddress1", ["a@b.com", "c@d.com"])
pii.mask("john@example.com", "EMAIL_ADDRESS", pii.MaskMode.STAR)

# Higher-level masking for data-source tools (used by crmagent, dba, ...):
pii.redact_text("Member John Dane, 604-767-5875")          # span-redact free text
pii.redact_records(rows, skip_fields={"createdon", "id"})  # auto-classify + mask a record set
```

### `redact_text(text, mode_overrides=None) -> str`
Span-redacts every PII finding inside a free-text string (overlapping spans are merged so
no sub-span leaks). Mode per entity from `default_mode_for`, overridable via `mode_overrides`.

### `redact_records(records, sample_size=25, freetext_min_len=30, mode_overrides=None, skip_fields=None) -> list`
Masks a list of record dicts (returns a new list). Per top-level string column: long columns
(avg len ≥ `freetext_min_len`) are span-redacted; shorter columns are classified via
`classify_column` and whole-masked if PII. `skip_fields` (case-insensitive) are preserved
verbatim — pass system/audit columns so timestamps/codes/GUIDs aren't mistaken for PII.
Nested lists/dicts are recursed and their strings span-redacted. Used to guarantee PII is
masked **before** data leaves a tool boundary; see `~/.claude/agentic-guardrails.md` §3.

## Configuration

- `PII_SCORE_THRESHOLD` (env, default `0.4`) — minimum Presidio score for findings
- `PII_FILE_MAX_BYTES` (env, default `2_097_152`) — max bytes read per file in `scan_file`
- `PII_FILE_MAX_ROWS` (env, default `10000`) — max rows scanned per CSV/Excel/JSONL

## Custom recognizers

Always-on. Loaded once per process via `lru_cache`.

| Entity | Pattern | Notes |
|---|---|---|
| `STREET_ADDRESS` | Number + street name + suffix | Matches "147 Macara Cres", rejects "Ottawa" |
| `CA_SIN` | 9 digits, Luhn-validated | Rejects random 9-digit runs |
| `CA_PASSPORT` | 2 letters + 6 digits | Base score 0.35; needs context word "passport" |
| `CA_OHIP` | 10 digits 4-3-3 with separator | Optional 2-letter version code |
| `CA_RAMQ` | 4 letters + 8 digits | Context words: ramq, assurance, maladie |
| `CA_DRIVER_LICENSE` | Ontario or Quebec format | Context words: driver, licence, permis |

## Setup

This server requires Presidio + spaCy. After cloning:

```bash
cd ~/.agents/mcp/pii
uv sync --extra dev --extra pdf --extra image
# The spaCy model (en_core_web_lg) is a declared dependency and installs automatically.
```

## Project wiring

`.mcp.json` entry:
```json
{
  "pii": {
    "command": "uv",
    "args": ["--directory", "C:/Users/jjiao/.agents/mcp/pii", "run", "python", "server.py"]
  }
}
```
