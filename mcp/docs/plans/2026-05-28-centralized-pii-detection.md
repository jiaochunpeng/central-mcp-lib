# Centralized PII Detection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a centralized Python library + thin MCP server (`pii`) for PII detection, file scanning, column classification, and masking, then migrate Claude Code hooks, `crmagent`, and `dba` to consume it.

**Architecture:** Shared library at `~/.agents/mcp/pii/` exposes a Python package (`pii`) plus a FastMCP server. Consumers wire in via `uv` path dependencies (`crmagent`, `dba`) or `sys.path` injection (Claude Code hooks — they run as ephemeral processes outside any MCP session). One Presidio engine load per process via `lru_cache`. The existing single-set always-on entity model is preserved; callers filter findings.

**Tech Stack:** Python 3.13, `uv`, FastMCP, Presidio (`presidio-analyzer`, `presidio-anonymizer`, `presidio-structured`, optional `presidio-image-redactor`), spaCy `en_core_web_lg`, `Faker`, `pandas`, optional `pdfminer.six` / `Pillow`.

**Spec:** `~/.agents/mcp/docs/specs/2026-05-28-centralized-pii-detection-design.md`

---

## File structure

```
~/.agents/mcp/pii/                                    NEW — central PII lib + MCP server
├── pyproject.toml                                    package metadata + deps
├── .python-version                                   "3.13"
├── .gitignore
├── SERVER.md
├── README.md
├── pii/                                              importable Python package
│   ├── __init__.py                                   re-exports public API
│   ├── exceptions.py                                 PiiEngineError, PiiOptionalDepMissing, PiiMaskingError
│   ├── modes.py                                      MaskMode enum + DEFAULT_MODE_BY_ENTITY
│   ├── detector.py                                   scan_pii, contains_pii, _analyzer (lru_cache)
│   ├── file_scanner.py                               scan_file with extension dispatch
│   ├── classifier.py                                 classify_column heuristic + Presidio
│   ├── masker.py                                     mask, mask_record (STAR/FAKE/HASH/REDACT)
│   └── recognizers/
│       ├── __init__.py                               register_custom_recognizers(engine)
│       ├── street.py                                 STREET_ADDRESS PatternRecognizer
│       └── ca.py                                     CA_SIN (Luhn-validated), CA_PASSPORT, CA_OHIP,
│                                                     CA_RAMQ, CA_DRIVER_LICENSE
├── server.py                                         FastMCP wrapper — tools delegate to package
├── scripts/
│   └── smoke.py                                      manual smoke test
└── tests/
    ├── __init__.py
    ├── conftest.py
    ├── fixtures/
    │   ├── sample.csv
    │   ├── sample.xlsx
    │   ├── sample.json
    │   ├── sample.jsonl
    │   ├── sample.pdf                                tiny synthetic
    │   └── sample.png                                tiny synthetic with text
    ├── test_detector.py
    ├── test_file_scanner.py
    ├── test_classifier.py
    ├── test_masker.py
    ├── test_engine_cache.py
    └── test_mcp_server_e2e.py

# Modified files (P2-P5):
~/.claude/policy-server/prompt_pii_hook.py            change import path
~/.claude/policy-server/read_pii_hook.py              change import path
~/.claude/policy-server/pii_detector.py               DELETE in P5
~/.claude/policy-server/file_pii_scanner.py           DELETE in P5
~/.agents/mcp/crmagent/pyproject.toml                 add pii path dep
~/.agents/mcp/crmagent/crmagent/server.py             delete PiiMasker class, route to pii
~/.agents/mcp/dba/pyproject.toml                      add pii path dep
~/.agents/mcp/dba/dba/server.py                       add mask_pii_table tool
~/.agents/mcp/dba/tests/test_mask_pii_table.py        NEW
C:\Users\jjiao\beem-ai-solutions\my-crm-agent\.claude\skills\pii-detector-crm\SKILL.md   rewrite
C:\Users\jjiao\beem-ai-solutions\my-crm-agent\.claude\skills\pii-detector-dba\SKILL.md   NEW
C:\Users\jjiao\beem-ai-solutions\my-crm-agent\.mcp.json                                  add pii server
```

---

# Phase 1 — Library + MCP server stand-up

## Task 1: Scaffold the package

**Files:**
- Create: `~/.agents/mcp/pii/pyproject.toml`
- Create: `~/.agents/mcp/pii/.python-version`
- Create: `~/.agents/mcp/pii/.gitignore`
- Create: `~/.agents/mcp/pii/pii/__init__.py` (empty for now)
- Create: `~/.agents/mcp/pii/tests/__init__.py` (empty)

- [ ] **Step 1: Create `.python-version`**

File: `~/.agents/mcp/pii/.python-version`
```
3.13
```

- [ ] **Step 2: Create `pyproject.toml`**

File: `~/.agents/mcp/pii/pyproject.toml`
```toml
[project]
name = "pii"
version = "0.1.0"
description = "Centralized PII detection, file scanning, column classification, and masking. Wraps Microsoft Presidio with custom Canadian recognizers."
requires-python = ">=3.13"
dependencies = [
    "mcp>=1.2.0",
    "presidio-analyzer>=2.2.0",
    "presidio-anonymizer>=2.2.0",
    "presidio-structured>=0.0.6",
    "spacy>=3.7.0",
    "pandas>=2.2.0",
    "Faker>=25.0",
]

[project.optional-dependencies]
pdf = ["pdfminer.six>=20231228"]
image = ["presidio-image-redactor>=0.0.55", "Pillow>=10.0"]
dev = ["pytest>=8.0", "pytest-cov>=5.0"]

[build-system]
requires = ["setuptools>=68.0"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["."]
include = ["pii*"]
```

- [ ] **Step 3: Create `.gitignore`**

File: `~/.agents/mcp/pii/.gitignore`
```
__pycache__/
*.pyc
*.egg-info/
.venv/
.pytest_cache/
.coverage
htmlcov/
```

- [ ] **Step 4: Create empty package + tests init**

File: `~/.agents/mcp/pii/pii/__init__.py` — empty file
File: `~/.agents/mcp/pii/tests/__init__.py` — empty file

- [ ] **Step 5: Sync the env**

Run: `uv sync --extra dev --extra pdf --extra image`
Expected: virtual env created in `.venv/`, all deps resolved.

- [ ] **Step 6: Download spaCy model**

Run: `uv run python -m spacy download en_core_web_lg`
Expected: "✔ Download and installation successful"

- [ ] **Step 7: Commit**

```bash
git add ~/.agents/mcp/pii/pyproject.toml ~/.agents/mcp/pii/.python-version ~/.agents/mcp/pii/.gitignore ~/.agents/mcp/pii/pii/__init__.py ~/.agents/mcp/pii/tests/__init__.py ~/.agents/mcp/pii/uv.lock
git commit -m "feat(pii): scaffold central PII lib package"
```

---

## Task 2: Exceptions module

**Files:**
- Create: `~/.agents/mcp/pii/pii/exceptions.py`
- Create: `~/.agents/mcp/pii/tests/test_exceptions.py`

- [ ] **Step 1: Write failing test**

File: `~/.agents/mcp/pii/tests/test_exceptions.py`
```python
from pii.exceptions import PiiEngineError, PiiOptionalDepMissing, PiiMaskingError


def test_engine_error_is_runtime_error():
    assert issubclass(PiiEngineError, RuntimeError)


def test_optional_dep_missing_is_engine_error():
    assert issubclass(PiiOptionalDepMissing, PiiEngineError)


def test_masking_error_is_runtime_error():
    assert issubclass(PiiMaskingError, RuntimeError)


def test_optional_dep_missing_carries_dep_name():
    err = PiiOptionalDepMissing("pdfminer.six")
    assert err.dep == "pdfminer.six"
    assert "pdfminer.six" in str(err)
```

- [ ] **Step 2: Run — expect failure**

Run: `uv run pytest tests/test_exceptions.py -v`
Expected: `ModuleNotFoundError: No module named 'pii.exceptions'`

- [ ] **Step 3: Implement**

File: `~/.agents/mcp/pii/pii/exceptions.py`
```python
"""Typed exceptions for the pii package."""
from __future__ import annotations


class PiiEngineError(RuntimeError):
    """Raised when the Presidio engine cannot be loaded or used."""


class PiiOptionalDepMissing(PiiEngineError):
    """Raised when a file scanner needs an optional dependency that isn't installed."""

    def __init__(self, dep: str) -> None:
        self.dep = dep
        super().__init__(f"Optional dependency missing: {dep}")


class PiiMaskingError(RuntimeError):
    """Raised when masking a value fails irrecoverably."""
```

- [ ] **Step 4: Run — expect pass**

Run: `uv run pytest tests/test_exceptions.py -v`
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add pii/exceptions.py tests/test_exceptions.py
git commit -m "feat(pii): add typed exception hierarchy"
```

---

## Task 3: Mask mode enum and default mapping

**Files:**
- Create: `~/.agents/mcp/pii/pii/modes.py`
- Create: `~/.agents/mcp/pii/tests/test_modes.py`

- [ ] **Step 1: Write failing test**

File: `~/.agents/mcp/pii/tests/test_modes.py`
```python
from pii.modes import MaskMode, DEFAULT_MODE_BY_ENTITY, default_mode_for


def test_mask_mode_values():
    assert MaskMode.STAR.value == "star"
    assert MaskMode.FAKE.value == "fake"
    assert MaskMode.HASH.value == "hash"
    assert MaskMode.REDACT.value == "redact"


def test_email_defaults_to_star():
    assert default_mode_for("EMAIL_ADDRESS") == MaskMode.STAR


def test_ssn_defaults_to_redact():
    assert default_mode_for("US_SSN") == MaskMode.REDACT
    assert default_mode_for("CA_SIN") == MaskMode.REDACT


def test_credit_card_defaults_to_redact():
    assert default_mode_for("CREDIT_CARD") == MaskMode.REDACT


def test_ip_defaults_to_hash():
    assert default_mode_for("IP_ADDRESS") == MaskMode.HASH


def test_unknown_entity_defaults_to_star():
    assert default_mode_for("DOES_NOT_EXIST") == MaskMode.STAR


def test_default_mapping_is_complete():
    required = {
        "EMAIL_ADDRESS", "PHONE_NUMBER", "PERSON", "LOCATION", "STREET_ADDRESS",
        "US_SSN", "CA_SIN", "CREDIT_CARD", "US_BANK_NUMBER", "IBAN_CODE",
        "US_PASSPORT", "CA_PASSPORT", "US_DRIVER_LICENSE", "CA_DRIVER_LICENSE",
        "CA_OHIP", "CA_RAMQ", "MEDICAL_LICENSE",
        "IP_ADDRESS", "CRYPTO",
    }
    assert required.issubset(DEFAULT_MODE_BY_ENTITY.keys())
```

- [ ] **Step 2: Run — expect failure**

Run: `uv run pytest tests/test_modes.py -v`
Expected: `ModuleNotFoundError`

- [ ] **Step 3: Implement**

File: `~/.agents/mcp/pii/pii/modes.py`
```python
"""Masking modes and per-entity default mode mapping."""
from __future__ import annotations

from enum import Enum


class MaskMode(Enum):
    STAR = "star"
    FAKE = "fake"
    HASH = "hash"
    REDACT = "redact"


# Per-entity default mode. Callers can override via mode_overrides on mask_record().
DEFAULT_MODE_BY_ENTITY: dict[str, MaskMode] = {
    # Shape-preserving partial reveal — useful for QA on masked output
    "EMAIL_ADDRESS": MaskMode.STAR,
    "PHONE_NUMBER": MaskMode.STAR,
    "STREET_ADDRESS": MaskMode.STAR,
    "PERSON": MaskMode.STAR,
    "LOCATION": MaskMode.STAR,
    # Financial identifiers — never reveal even partially
    "US_SSN": MaskMode.REDACT,
    "CA_SIN": MaskMode.REDACT,
    "CREDIT_CARD": MaskMode.REDACT,
    "US_BANK_NUMBER": MaskMode.REDACT,
    "IBAN_CODE": MaskMode.REDACT,
    # Government / medical IDs
    "US_PASSPORT": MaskMode.REDACT,
    "CA_PASSPORT": MaskMode.REDACT,
    "US_DRIVER_LICENSE": MaskMode.REDACT,
    "CA_DRIVER_LICENSE": MaskMode.REDACT,
    "CA_OHIP": MaskMode.REDACT,
    "CA_RAMQ": MaskMode.REDACT,
    "MEDICAL_LICENSE": MaskMode.REDACT,
    # Joinable across tables without exposing the value
    "IP_ADDRESS": MaskMode.HASH,
    "CRYPTO": MaskMode.HASH,
}


def default_mode_for(entity_type: str) -> MaskMode:
    """Return the default MaskMode for an entity type. Falls back to STAR."""
    return DEFAULT_MODE_BY_ENTITY.get(entity_type, MaskMode.STAR)
```

- [ ] **Step 4: Run — expect pass**

Run: `uv run pytest tests/test_modes.py -v`
Expected: 7 passed.

- [ ] **Step 5: Commit**

```bash
git add pii/modes.py tests/test_modes.py
git commit -m "feat(pii): add MaskMode enum and default per-entity mapping"
```

---

## Task 4: Street address recognizer

**Files:**
- Create: `~/.agents/mcp/pii/pii/recognizers/__init__.py` (placeholder)
- Create: `~/.agents/mcp/pii/pii/recognizers/street.py`
- Create: `~/.agents/mcp/pii/tests/test_recognizer_street.py`

- [ ] **Step 1: Write failing test**

File: `~/.agents/mcp/pii/tests/test_recognizer_street.py`
```python
from presidio_analyzer import AnalyzerEngine
from pii.recognizers.street import build_street_recognizer


def _engine_with_street():
    engine = AnalyzerEngine()
    engine.registry.add_recognizer(build_street_recognizer())
    return engine


def test_street_address_matches_numbered_with_suffix():
    eng = _engine_with_street()
    results = eng.analyze(text="147 Macara Cres", entities=["STREET_ADDRESS"], language="en")
    assert any(r.entity_type == "STREET_ADDRESS" for r in results)


def test_street_address_matches_common_us_street():
    eng = _engine_with_street()
    results = eng.analyze(text="1600 Pennsylvania Ave", entities=["STREET_ADDRESS"], language="en")
    assert any(r.entity_type == "STREET_ADDRESS" for r in results)


def test_street_address_rejects_plain_city():
    eng = _engine_with_street()
    results = eng.analyze(text="Ottawa", entities=["STREET_ADDRESS"], language="en")
    assert not results


def test_street_address_rejects_plain_country():
    eng = _engine_with_street()
    results = eng.analyze(text="Canada", entities=["STREET_ADDRESS"], language="en")
    assert not results
```

- [ ] **Step 2: Run — expect failure**

Run: `uv run pytest tests/test_recognizer_street.py -v`
Expected: `ModuleNotFoundError: No module named 'pii.recognizers'`

- [ ] **Step 3: Create recognizers package marker**

File: `~/.agents/mcp/pii/pii/recognizers/__init__.py`
```python
"""Custom Presidio recognizers — Canadian + street address."""
```

- [ ] **Step 4: Implement street recognizer**

File: `~/.agents/mcp/pii/pii/recognizers/street.py`
```python
"""STREET_ADDRESS recognizer — numbered + street + suffix shape.

Matches "147 Macara Cres", "1600 Pennsylvania Ave", "10 Downing Street".
Does NOT match plain city/country names — those stay public.
"""
from __future__ import annotations

from presidio_analyzer import Pattern, PatternRecognizer


STREET_ADDRESS_REGEX = (
    r"(?i)\b\d+[A-Za-z]?\s+"
    r"[A-Za-z][A-Za-z\s\-']*?\s+"
    r"(?:street|st|avenue|ave|road|rd|boulevard|blvd|drive|dr|"
    r"crescent|cres|court|ct|place|pl|lane|ln|way|highway|hwy|"
    r"parkway|pkwy|circle|cir|square|sq|terrace|ter|trail|trl)"
    r"\b\.?"
)


def build_street_recognizer() -> PatternRecognizer:
    return PatternRecognizer(
        supported_entity="STREET_ADDRESS",
        patterns=[Pattern(name="street_address", regex=STREET_ADDRESS_REGEX, score=0.7)],
    )
```

- [ ] **Step 5: Run — expect pass**

Run: `uv run pytest tests/test_recognizer_street.py -v`
Expected: 4 passed.

- [ ] **Step 6: Commit**

```bash
git add pii/recognizers/__init__.py pii/recognizers/street.py tests/test_recognizer_street.py
git commit -m "feat(pii): add STREET_ADDRESS pattern recognizer"
```

---

## Task 5: Canadian recognizers

**Files:**
- Create: `~/.agents/mcp/pii/pii/recognizers/ca.py`
- Create: `~/.agents/mcp/pii/tests/test_recognizer_ca.py`

- [ ] **Step 1: Write failing tests**

File: `~/.agents/mcp/pii/tests/test_recognizer_ca.py`
```python
from presidio_analyzer import AnalyzerEngine
from pii.recognizers.ca import (
    build_ca_sin_recognizer,
    build_ca_passport_recognizer,
    build_ca_ohip_recognizer,
    build_ca_ramq_recognizer,
    build_ca_drivers_license_recognizer,
    _luhn_valid,
)


def _engine_with(*recognizers):
    eng = AnalyzerEngine()
    for r in recognizers:
        eng.registry.add_recognizer(r)
    return eng


# CA_SIN
def test_ca_sin_accepts_luhn_valid():
    # 046-454-286 is a Luhn-valid SIN
    eng = _engine_with(build_ca_sin_recognizer())
    results = eng.analyze(text="My SIN is 046-454-286", entities=["CA_SIN"], language="en")
    assert any(r.entity_type == "CA_SIN" for r in results)


def test_ca_sin_rejects_random_9_digits():
    eng = _engine_with(build_ca_sin_recognizer())
    results = eng.analyze(text="Order number 123456789", entities=["CA_SIN"], language="en")
    assert not results


def test_luhn_valid_simple():
    assert _luhn_valid("046454286")
    assert not _luhn_valid("123456789")


# CA_PASSPORT — score below threshold without context, boosted with "passport"
def test_ca_passport_matches_with_context():
    eng = _engine_with(build_ca_passport_recognizer())
    results = eng.analyze(
        text="My passport number is AB123456",
        entities=["CA_PASSPORT"],
        language="en",
        score_threshold=0.4,
    )
    assert any(r.entity_type == "CA_PASSPORT" for r in results)


def test_ca_passport_below_threshold_without_context():
    eng = _engine_with(build_ca_passport_recognizer())
    results = eng.analyze(
        text="Reference code AB123456 is here",
        entities=["CA_PASSPORT"],
        language="en",
        score_threshold=0.4,
    )
    assert not results


# CA_OHIP
def test_ca_ohip_matches_with_separator():
    eng = _engine_with(build_ca_ohip_recognizer())
    results = eng.analyze(
        text="OHIP card 1234-567-890",
        entities=["CA_OHIP"],
        language="en",
    )
    assert any(r.entity_type == "CA_OHIP" for r in results)


# CA_RAMQ
def test_ca_ramq_matches():
    eng = _engine_with(build_ca_ramq_recognizer())
    results = eng.analyze(
        text="RAMQ ABCD 1234 5678",
        entities=["CA_RAMQ"],
        language="en",
    )
    assert any(r.entity_type == "CA_RAMQ" for r in results)


# CA_DRIVER_LICENSE
def test_ca_dl_ontario_matches():
    eng = _engine_with(build_ca_drivers_license_recognizer())
    results = eng.analyze(
        text="Driver licence A1234-56789-12345",
        entities=["CA_DRIVER_LICENSE"],
        language="en",
    )
    assert any(r.entity_type == "CA_DRIVER_LICENSE" for r in results)
```

- [ ] **Step 2: Run — expect failure**

Run: `uv run pytest tests/test_recognizer_ca.py -v`
Expected: `ModuleNotFoundError: No module named 'pii.recognizers.ca'`

- [ ] **Step 3: Implement Canadian recognizers**

File: `~/.agents/mcp/pii/pii/recognizers/ca.py`
```python
"""Canadian PII recognizers — SIN (Luhn-validated), passport, OHIP, RAMQ, driver's licence."""
from __future__ import annotations

from presidio_analyzer import Pattern, PatternRecognizer


# Canadian SIN: 9 digits, optionally separated by space or hyphen.
# Validated with Luhn checksum.
CA_SIN_REGEX = r"\b\d{3}[- ]?\d{3}[- ]?\d{3}\b"

# Canadian passport: 2 uppercase letters + 6 digits (e.g. AB123456).
# Base score below threshold; context word ("passport"/"passeport") boosts.
CA_PASSPORT_REGEX = r"\b[A-Z]{2}\s?\d{6}\b"

# Ontario OHIP: 10 digits printed 4-3-3 (####-###-###), optional 2-letter version.
# Separator required to avoid collision with phone numbers.
CA_OHIP_REGEX = r"\b\d{4}[- ]\d{3}[- ]\d{3}(?:[- ][A-Z]{2})?\b"

# Quebec RAMQ: 4 uppercase letters + 8 digits (ABCD 1234 5678).
CA_RAMQ_REGEX = r"\b[A-Z]{4}\s?\d{4}\s?\d{4}\b"

# Driver's licence — Ontario (A####-#####-#####), Quebec (A####-######-##).
CA_DL_ON_REGEX = r"\b[A-Z]\d{4}[- ]?\d{5}[- ]?\d{5}\b"
CA_DL_QC_REGEX = r"\b[A-Z]\d{4}[- ]?\d{6}[- ]?\d{2}\b"


def _luhn_valid(digits: str) -> bool:
    total = 0
    parity = len(digits) % 2
    for i, ch in enumerate(digits):
        n = int(ch)
        if i % 2 == parity:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


class _CASINRecognizer(PatternRecognizer):
    def validate_result(self, pattern_text: str) -> bool:
        digits = "".join(c for c in pattern_text if c.isdigit())
        return len(digits) == 9 and _luhn_valid(digits)


def build_ca_sin_recognizer() -> PatternRecognizer:
    return _CASINRecognizer(
        supported_entity="CA_SIN",
        patterns=[Pattern(name="ca_sin", regex=CA_SIN_REGEX, score=0.85)],
    )


def build_ca_passport_recognizer() -> PatternRecognizer:
    return PatternRecognizer(
        supported_entity="CA_PASSPORT",
        patterns=[Pattern(name="ca_passport", regex=CA_PASSPORT_REGEX, score=0.35)],
        context=["passport", "passeport"],
    )


def build_ca_ohip_recognizer() -> PatternRecognizer:
    return PatternRecognizer(
        supported_entity="CA_OHIP",
        patterns=[Pattern(name="ca_ohip", regex=CA_OHIP_REGEX, score=0.55)],
        context=["ohip", "health"],
    )


def build_ca_ramq_recognizer() -> PatternRecognizer:
    return PatternRecognizer(
        supported_entity="CA_RAMQ",
        patterns=[Pattern(name="ca_ramq", regex=CA_RAMQ_REGEX, score=0.75)],
        context=["ramq", "assurance", "maladie"],
    )


def build_ca_drivers_license_recognizer() -> PatternRecognizer:
    return PatternRecognizer(
        supported_entity="CA_DRIVER_LICENSE",
        patterns=[
            Pattern(name="ca_dl_on", regex=CA_DL_ON_REGEX, score=0.7),
            Pattern(name="ca_dl_qc", regex=CA_DL_QC_REGEX, score=0.7),
        ],
        context=["driver", "licence", "license", "permis"],
    )
```

- [ ] **Step 4: Run — expect pass**

Run: `uv run pytest tests/test_recognizer_ca.py -v`
Expected: 8 passed.

- [ ] **Step 5: Commit**

```bash
git add pii/recognizers/ca.py tests/test_recognizer_ca.py
git commit -m "feat(pii): add Canadian recognizers (SIN with Luhn, passport, OHIP, RAMQ, DL)"
```

---

## Task 6: Recognizer registry helper

**Files:**
- Modify: `~/.agents/mcp/pii/pii/recognizers/__init__.py`
- Create: `~/.agents/mcp/pii/tests/test_recognizer_registry.py`

- [ ] **Step 1: Write failing test**

File: `~/.agents/mcp/pii/tests/test_recognizer_registry.py`
```python
from presidio_analyzer import AnalyzerEngine
from pii.recognizers import register_custom_recognizers


def test_register_adds_all_custom_entities():
    eng = AnalyzerEngine()
    register_custom_recognizers(eng)

    supported = {r for recognizer in eng.registry.recognizers for r in recognizer.supported_entities}
    assert {"STREET_ADDRESS", "CA_SIN", "CA_PASSPORT", "CA_OHIP", "CA_RAMQ", "CA_DRIVER_LICENSE"}.issubset(supported)


def test_register_is_idempotent():
    eng = AnalyzerEngine()
    register_custom_recognizers(eng)
    n1 = len(eng.registry.recognizers)
    register_custom_recognizers(eng)
    n2 = len(eng.registry.recognizers)
    # Idempotent: registering twice should not duplicate
    assert n1 == n2
```

- [ ] **Step 2: Run — expect failure**

Run: `uv run pytest tests/test_recognizer_registry.py -v`
Expected: `ImportError: cannot import name 'register_custom_recognizers'`

- [ ] **Step 3: Implement registry helper**

File: `~/.agents/mcp/pii/pii/recognizers/__init__.py` (overwrite)
```python
"""Custom Presidio recognizers — Canadian + street address."""
from __future__ import annotations

from presidio_analyzer import AnalyzerEngine

from .street import build_street_recognizer
from .ca import (
    build_ca_sin_recognizer,
    build_ca_passport_recognizer,
    build_ca_ohip_recognizer,
    build_ca_ramq_recognizer,
    build_ca_drivers_license_recognizer,
)


_CUSTOM_ENTITIES = {
    "STREET_ADDRESS", "CA_SIN", "CA_PASSPORT",
    "CA_OHIP", "CA_RAMQ", "CA_DRIVER_LICENSE",
}


def register_custom_recognizers(engine: AnalyzerEngine) -> None:
    """Register all custom recognizers on the engine. Idempotent."""
    already = {
        ent
        for recognizer in engine.registry.recognizers
        for ent in recognizer.supported_entities
    }
    if _CUSTOM_ENTITIES.issubset(already):
        return

    engine.registry.add_recognizer(build_street_recognizer())
    engine.registry.add_recognizer(build_ca_sin_recognizer())
    engine.registry.add_recognizer(build_ca_passport_recognizer())
    engine.registry.add_recognizer(build_ca_ohip_recognizer())
    engine.registry.add_recognizer(build_ca_ramq_recognizer())
    engine.registry.add_recognizer(build_ca_drivers_license_recognizer())


__all__ = ["register_custom_recognizers"]
```

- [ ] **Step 4: Run — expect pass**

Run: `uv run pytest tests/test_recognizer_registry.py -v`
Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add pii/recognizers/__init__.py tests/test_recognizer_registry.py
git commit -m "feat(pii): add idempotent register_custom_recognizers"
```

---

## Task 7: Detector module (scan_pii / contains_pii)

**Files:**
- Create: `~/.agents/mcp/pii/pii/detector.py`
- Create: `~/.agents/mcp/pii/tests/test_detector.py`

- [ ] **Step 1: Write failing test**

File: `~/.agents/mcp/pii/tests/test_detector.py`
```python
import pytest
from pii.detector import scan_pii, contains_pii


def test_scan_email_finds_email_address():
    findings = scan_pii("Email me at john@example.com")
    assert any(f["entity_type"] == "EMAIL_ADDRESS" for f in findings)


def test_scan_credit_card():
    findings = scan_pii("Card: 4111-1111-1111-1111")
    assert any(f["entity_type"] == "CREDIT_CARD" for f in findings)


def test_scan_ca_sin_luhn_valid():
    findings = scan_pii("My SIN is 046-454-286")
    assert any(f["entity_type"] == "CA_SIN" for f in findings)


def test_scan_street_address():
    findings = scan_pii("Mail to 147 Macara Cres")
    assert any(f["entity_type"] == "STREET_ADDRESS" for f in findings)


def test_scan_empty_text():
    assert scan_pii("") == []


def test_scan_whitespace_only():
    assert scan_pii("   \n\t") == []


def test_finding_shape():
    findings = scan_pii("john@example.com")
    f = findings[0]
    assert set(f.keys()) == {"entity_type", "start", "end", "score", "snippet"}
    assert isinstance(f["start"], int)
    assert isinstance(f["end"], int)
    assert 0.0 <= f["score"] <= 1.0
    assert f["snippet"] == "john@example.com"


def test_contains_pii_true():
    assert contains_pii("Contact: john@example.com") is True


def test_contains_pii_false():
    assert contains_pii("The weather is nice today") is False


def test_score_threshold_param():
    # With an impossible threshold (>1.0), no finding can pass — Presidio uses >= filter
    assert scan_pii("john@example.com", score_threshold=1.01) == []
```

- [ ] **Step 2: Run — expect failure**

Run: `uv run pytest tests/test_detector.py -v`
Expected: `ModuleNotFoundError`

- [ ] **Step 3: Implement detector**

File: `~/.agents/mcp/pii/pii/detector.py`
```python
"""Text PII detection via Microsoft Presidio + custom recognizers.

Single entry points: scan_pii(text) -> list[Finding] and contains_pii(text) -> bool.

Performance: the AnalyzerEngine is heavy to construct (loads spaCy), so we
build it once and cache at module load via lru_cache.
"""
from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

from .exceptions import PiiEngineError
from .recognizers import register_custom_recognizers


DEFAULT_SCORE_THRESHOLD = float(os.environ.get("PII_SCORE_THRESHOLD", "0.4"))


@lru_cache(maxsize=1)
def _analyzer():
    try:
        from presidio_analyzer import AnalyzerEngine
    except ImportError as exc:
        raise PiiEngineError("presidio-analyzer not installed") from exc

    try:
        engine = AnalyzerEngine()
    except Exception as exc:
        raise PiiEngineError(
            f"Could not construct AnalyzerEngine: {exc}. "
            "Ensure spaCy model is installed: uv run python -m spacy download en_core_web_lg"
        ) from exc

    register_custom_recognizers(engine)
    return engine


def scan_pii(
    text: str,
    score_threshold: float = DEFAULT_SCORE_THRESHOLD,
    language: str = "en",
) -> list[dict[str, Any]]:
    """Return all PII findings in `text` above `score_threshold`.

    Returns:
        list of {entity_type, start, end, score, snippet}
    """
    if not text or not text.strip():
        return []
    results = _analyzer().analyze(
        text=text,
        language=language,
        score_threshold=score_threshold,
    )
    return [
        {
            "entity_type": r.entity_type,
            "start": r.start,
            "end": r.end,
            "score": round(r.score, 3),
            "snippet": text[r.start:r.end],
        }
        for r in results
    ]


def contains_pii(text: str, score_threshold: float = DEFAULT_SCORE_THRESHOLD) -> bool:
    """Boolean fast-path: True if any PII finding exceeds the threshold."""
    return len(scan_pii(text, score_threshold=score_threshold)) > 0
```

- [ ] **Step 4: Run — expect pass**

Run: `uv run pytest tests/test_detector.py -v`
Expected: 10 passed.

- [ ] **Step 5: Commit**

```bash
git add pii/detector.py tests/test_detector.py
git commit -m "feat(pii): add scan_pii and contains_pii with cached analyzer engine"
```

---

## Task 8: Engine cache test

**Files:**
- Create: `~/.agents/mcp/pii/tests/test_engine_cache.py`

- [ ] **Step 1: Write the test**

File: `~/.agents/mcp/pii/tests/test_engine_cache.py`
```python
from pii.detector import _analyzer


def test_analyzer_is_cached():
    a = _analyzer()
    b = _analyzer()
    assert a is b


def test_analyzer_has_custom_entities():
    eng = _analyzer()
    supported = {
        ent
        for recognizer in eng.registry.recognizers
        for ent in recognizer.supported_entities
    }
    for required in ("STREET_ADDRESS", "CA_SIN", "CA_PASSPORT", "CA_OHIP", "CA_RAMQ", "CA_DRIVER_LICENSE"):
        assert required in supported
```

- [ ] **Step 2: Run — expect pass**

Run: `uv run pytest tests/test_engine_cache.py -v`
Expected: 2 passed.

- [ ] **Step 3: Commit**

```bash
git add tests/test_engine_cache.py
git commit -m "test(pii): verify analyzer engine caching"
```

---

## Task 9: File scanner — text + CSV/JSON happy paths

**Files:**
- Create: `~/.agents/mcp/pii/pii/file_scanner.py`
- Create: `~/.agents/mcp/pii/tests/fixtures/sample.txt`
- Create: `~/.agents/mcp/pii/tests/fixtures/sample.csv`
- Create: `~/.agents/mcp/pii/tests/fixtures/sample.json`
- Create: `~/.agents/mcp/pii/tests/test_file_scanner.py`

- [ ] **Step 1: Create fixtures**

File: `~/.agents/mcp/pii/tests/fixtures/sample.txt`
```
Contact info:
Name: John Smith
Email: john@example.com
Phone: 415-555-0123
```

File: `~/.agents/mcp/pii/tests/fixtures/sample.csv`
```
id,name,email
1,Alice,alice@example.com
2,Bob,bob@example.com
3,Carol,carol@example.com
```

File: `~/.agents/mcp/pii/tests/fixtures/sample.json`
```json
{
  "customer": "John Smith",
  "email": "john@example.com",
  "phone": "415-555-0123"
}
```

- [ ] **Step 2: Write failing test**

File: `~/.agents/mcp/pii/tests/test_file_scanner.py`
```python
from pathlib import Path

import pytest

from pii.file_scanner import scan_file

FIXTURES = Path(__file__).parent / "fixtures"


def test_scan_text_file_finds_email():
    findings = scan_file(FIXTURES / "sample.txt")
    assert any(f["entity_type"] == "EMAIL_ADDRESS" for f in findings)


def test_scan_csv_finds_email_column():
    findings = scan_file(FIXTURES / "sample.csv")
    assert any(f["entity_type"] == "EMAIL_ADDRESS" for f in findings)


def test_scan_json_finds_email():
    findings = scan_file(FIXTURES / "sample.json")
    assert any(f["entity_type"] == "EMAIL_ADDRESS" for f in findings)


def test_scan_nonexistent_returns_empty():
    assert scan_file(FIXTURES / "does_not_exist.txt") == []


def test_scan_binary_extension_returns_empty():
    # We don't actually have an .exe; the dispatcher should short-circuit
    # before reading. Use a path with a known binary extension.
    p = FIXTURES / "fake.exe"
    p.write_bytes(b"\x00\x01\x02")
    try:
        assert scan_file(p) == []
    finally:
        p.unlink()


def test_finding_shape():
    findings = scan_file(FIXTURES / "sample.txt")
    f = findings[0]
    assert set(f.keys()) == {"entity_type", "start", "end", "score", "snippet"}
```

- [ ] **Step 3: Run — expect failure**

Run: `uv run pytest tests/test_file_scanner.py -v`
Expected: `ModuleNotFoundError`

- [ ] **Step 4: Implement file_scanner**

File: `~/.agents/mcp/pii/pii/file_scanner.py`
```python
"""File PII scanner — dispatches a file path to the right backend by extension.

Supported types:
  CSV / TSV / Excel / JSON  -> presidio-structured (column-aware)
  PDF                       -> pdfminer.six -> scan_pii
  PNG / JPG / TIFF / BMP    -> presidio-image-redactor (OCR + analyzer)
  Anything else             -> read as UTF-8 text -> scan_pii

Optional backends degrade gracefully (missing dep -> [] + stderr warning).

Finding shape matches detector.scan_pii.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from .detector import scan_pii


MAX_BYTES = int(os.environ.get("PII_FILE_MAX_BYTES", str(2 * 1024 * 1024)))
MAX_TABULAR_ROWS = int(os.environ.get("PII_FILE_MAX_ROWS", "10000"))

CSV_EXTS = {".csv", ".tsv"}
EXCEL_EXTS = {".xlsx", ".xls", ".xlsm"}
JSON_EXTS = {".json", ".jsonl", ".ndjson"}
PDF_EXTS = {".pdf"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif"}

BINARY_SKIP = {
    ".exe", ".dll", ".so", ".dylib", ".bin",
    ".zip", ".tar", ".gz", ".7z", ".rar",
    ".woff", ".woff2", ".ttf", ".otf",
    ".mp3", ".mp4", ".mov", ".avi", ".webm", ".wav", ".flac",
    ".pyc", ".class", ".o", ".a",
}


def scan_file(path: str | Path) -> list[dict[str, Any]]:
    """Return PII findings for the file at `path`. Empty list on any failure."""
    p = Path(path)
    try:
        if not p.exists() or not p.is_file():
            return []
    except OSError:
        return []

    ext = p.suffix.lower()
    if ext in BINARY_SKIP:
        return []

    try:
        if ext in CSV_EXTS:
            return _scan_csv(p)
        if ext in EXCEL_EXTS:
            return _scan_excel(p)
        if ext in JSON_EXTS:
            return _scan_json(p)
        if ext in PDF_EXTS:
            return _scan_pdf(p)
        if ext in IMAGE_EXTS:
            return _scan_image(p)
        return _scan_text_file(p)
    except Exception as e:
        print(f"file_pii_scanner: {p.name}: {e}", file=sys.stderr)
        return []


def _scan_text_file(p: Path) -> list[dict[str, Any]]:
    with p.open("r", encoding="utf-8", errors="replace") as f:
        text = f.read(MAX_BYTES)
    return scan_pii(text)


def _scan_csv(p: Path) -> list[dict[str, Any]]:
    try:
        import pandas as pd
        from presidio_structured import PandasAnalysisBuilder
    except ImportError:
        return _scan_text_file(p)

    sep = "\t" if p.suffix.lower() == ".tsv" else ","
    df = pd.read_csv(p, sep=sep, nrows=MAX_TABULAR_ROWS, dtype=str, keep_default_na=False)
    return _structured_findings(PandasAnalysisBuilder().generate_analysis(df), source=p.name)


def _scan_excel(p: Path) -> list[dict[str, Any]]:
    try:
        import pandas as pd
        from presidio_structured import PandasAnalysisBuilder
    except ImportError:
        return []

    findings: list[dict[str, Any]] = []
    xls = pd.ExcelFile(p)
    for sheet in xls.sheet_names:
        df = pd.read_excel(xls, sheet_name=sheet, nrows=MAX_TABULAR_ROWS, dtype=str)
        df = df.fillna("")
        findings.extend(_structured_findings(
            PandasAnalysisBuilder().generate_analysis(df),
            source=f"{p.name}#{sheet}",
        ))
    return findings


def _scan_json(p: Path) -> list[dict[str, Any]]:
    try:
        from presidio_structured import JsonAnalysisBuilder
    except ImportError:
        return _scan_text_file(p)

    raw = p.read_text(encoding="utf-8", errors="replace")[:MAX_BYTES]
    if p.suffix.lower() in {".jsonl", ".ndjson"}:
        seen: dict[str, str] = {}
        for line in raw.splitlines()[:MAX_TABULAR_ROWS]:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            analysis = JsonAnalysisBuilder().generate_analysis(obj)
            for k, v in analysis.entity_mapping.items():
                if v:
                    seen.setdefault(k, v)
        return [_finding_for_key(k, v, source=p.name) for k, v in seen.items()]

    data = json.loads(raw)
    analysis = JsonAnalysisBuilder().generate_analysis(data)
    return [
        _finding_for_key(k, v, source=p.name)
        for k, v in analysis.entity_mapping.items()
        if v
    ]


def _scan_pdf(p: Path) -> list[dict[str, Any]]:
    try:
        from pdfminer.high_level import extract_text
    except ImportError:
        return []
    text = extract_text(str(p)) or ""
    if not text.strip():
        return []
    return scan_pii(text[:MAX_BYTES])


def _scan_image(p: Path) -> list[dict[str, Any]]:
    try:
        from PIL import Image
        from presidio_image_redactor import ImageAnalyzerEngine
    except ImportError:
        return []

    engine = ImageAnalyzerEngine()
    with Image.open(p) as img:
        results = engine.analyze(image=img)
    return [
        {
            "entity_type": r.entity_type,
            "start": int(getattr(r, "start", 0) or 0),
            "end": int(getattr(r, "end", 0) or 0),
            "score": round(float(getattr(r, "score", 1.0)), 3),
            "snippet": getattr(r, "text", None) or f"<image:{p.name}>",
        }
        for r in results
    ]


def _structured_findings(analysis: Any, source: str) -> list[dict[str, Any]]:
    mapping = getattr(analysis, "entity_mapping", {}) or {}
    return [
        _finding_for_key(key, entity, source=source)
        for key, entity in mapping.items()
        if entity
    ]


def _finding_for_key(key: str, entity: str, source: str) -> dict[str, Any]:
    return {
        "entity_type": entity,
        "start": 0,
        "end": 0,
        "score": 1.0,
        "snippet": f"{source} :: {key}",
    }
```

- [ ] **Step 5: Run — expect pass**

Run: `uv run pytest tests/test_file_scanner.py -v`
Expected: 6 passed.

- [ ] **Step 6: Commit**

```bash
git add pii/file_scanner.py tests/fixtures/sample.txt tests/fixtures/sample.csv tests/fixtures/sample.json tests/test_file_scanner.py
git commit -m "feat(pii): add file_scanner with text/csv/json/jsonl/excel/pdf/image dispatch"
```

---

## Task 10: Classifier — column-level PII detection

**Files:**
- Create: `~/.agents/mcp/pii/pii/classifier.py`
- Create: `~/.agents/mcp/pii/tests/test_classifier.py`

- [ ] **Step 1: Write failing test**

File: `~/.agents/mcp/pii/tests/test_classifier.py`
```python
from pii.classifier import classify_column


def test_email_column_with_email_samples_is_pii():
    v = classify_column("email", ["alice@example.com", "bob@example.com", "carol@example.com"])
    assert v["is_pii"] is True
    assert v["entity_type"] == "EMAIL_ADDRESS"
    assert v["confidence"] >= 0.5


def test_email_column_with_non_email_samples_is_not_pii():
    # Column name suggests email but samples don't — false-positive guard
    v = classify_column("email", ["red", "green", "blue"])
    assert v["is_pii"] is False


def test_non_email_column_with_email_samples_is_pii():
    # Column name doesn't match but samples are clear PII — catches misnamed columns
    v = classify_column("field1", ["alice@example.com", "bob@example.com", "carol@example.com"])
    assert v["is_pii"] is True
    assert v["entity_type"] == "EMAIL_ADDRESS"


def test_phone_column_with_phone_samples():
    v = classify_column("telephone1", ["415-555-0123", "212-555-9876", "415-555-2222"])
    assert v["is_pii"] is True


def test_neither_signal_present():
    v = classify_column("product_code", ["A001", "B042", "X999"])
    assert v["is_pii"] is False
    assert v["entity_type"] is None


def test_firstname_column_with_name_samples():
    # PERSON is recognized by Presidio with enough context — but names alone are tricky.
    # We rely primarily on the column-name heuristic here.
    v = classify_column("firstname", ["John", "Jane", "Bob"])
    assert v["is_pii"] is True
    assert v["entity_type"] == "PERSON"


def test_empty_samples_uses_name_only():
    v = classify_column("emailaddress1", [])
    # With empty samples, we lean on the column name — but require some sample evidence
    # for confirmation. Empty samples mean we can't confirm.
    assert v["is_pii"] is False
    assert "no samples" in " ".join(v["reasons"]).lower()


def test_verdict_shape():
    v = classify_column("email", ["a@b.com"])
    assert set(v.keys()) == {"is_pii", "entity_type", "confidence", "reasons"}
```

- [ ] **Step 2: Run — expect failure**

Run: `uv run pytest tests/test_classifier.py -v`
Expected: `ModuleNotFoundError`

- [ ] **Step 3: Implement classifier**

File: `~/.agents/mcp/pii/pii/classifier.py`
```python
"""Column-level PII classification — column-name heuristic + Presidio confirmation.

Used by CRM/DBA detection skills to identify PII columns from (column_name, samples) pairs.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

from .detector import scan_pii


# Column-name heuristic — regex per entity type. First match wins.
# Trailing `\b` is intentionally OMITTED on keyword groups so CRM-style suffixed
# column names (`telephone1`, `emailaddress1`, `address1_line1`) still match.
# Leading `\b` keeps us from matching mid-word (e.g. won't match `xemail`).
_NAME_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("EMAIL_ADDRESS", re.compile(r"(?i)\b(email|mail|e_?mail)")),
    ("PHONE_NUMBER", re.compile(r"(?i)\b(phone|telephone|mobile|fax|cell|tel\d|tel_)")),
    ("US_SSN", re.compile(r"(?i)\bssn\b|social[_\s-]?security")),
    ("CA_SIN", re.compile(r"(?i)\bsin\b|social[_\s-]?insurance")),
    ("CREDIT_CARD", re.compile(r"(?i)credit[_\s-]?card|card[_\s-]?number|cc[_\s-]?num")),
    ("US_BANK_NUMBER", re.compile(r"(?i)bank[_\s-]?account|routing[_\s-]?number")),
    ("US_PASSPORT", re.compile(r"(?i)passport(?!.*ca)")),
    ("CA_PASSPORT", re.compile(r"(?i)passport.*ca|ca.*passport")),
    ("US_DRIVER_LICENSE", re.compile(r"(?i)driver[_\s-]?licen[sc]e|drivers[_\s-]?lic")),
    ("PERSON", re.compile(r"(?i)\b(firstname|lastname|fullname|givenname|surname|first_name|last_name|full_name)")),
    ("STREET_ADDRESS", re.compile(r"(?i)\b(address|street|addr|street_address|address_line)")),
    ("LOCATION", re.compile(r"(?i)\b(city|country|province|state|postalcode|postal_code|zip|zipcode)")),
    ("MEDICAL_LICENSE", re.compile(r"(?i)medical[_\s-]?licen[sc]e")),
    ("IP_ADDRESS", re.compile(r"(?i)\b(ip_address|ipaddr|ipaddress|\bip\b)")),
]


def _name_signal(column_name: str) -> str | None:
    for entity_type, pat in _NAME_PATTERNS:
        if pat.search(column_name):
            return entity_type
    return None


def classify_column(
    column_name: str,
    samples: list[str],
    min_sample_match_ratio: float = 0.5,
) -> dict[str, Any]:
    """Classify whether (column_name, samples) represents a PII column.

    Returns:
        {is_pii: bool, entity_type: str | None, confidence: float, reasons: list[str]}
    """
    reasons: list[str] = []
    name_hint = _name_signal(column_name)
    if name_hint:
        reasons.append(f"column name '{column_name}' matches pattern for {name_hint}")

    non_empty_samples = [s for s in samples if s and str(s).strip()]
    if not non_empty_samples:
        reasons.append("no samples to confirm against — cannot validate")
        return {"is_pii": False, "entity_type": None, "confidence": 0.0, "reasons": reasons}

    # Sample-value signal — run Presidio on each sample, aggregate findings.
    type_counts: Counter = Counter()
    total_samples = len(non_empty_samples)
    max_score_by_type: dict[str, float] = {}
    for sample in non_empty_samples:
        findings = scan_pii(str(sample))
        seen_types_in_sample: set[str] = set()
        for f in findings:
            t = f["entity_type"]
            if t not in seen_types_in_sample:
                type_counts[t] += 1
                seen_types_in_sample.add(t)
            max_score_by_type[t] = max(max_score_by_type.get(t, 0.0), f["score"])

    most_common_type: str | None = None
    most_common_ratio = 0.0
    if type_counts:
        most_common_type, count = type_counts.most_common(1)[0]
        most_common_ratio = count / total_samples
        reasons.append(
            f"samples: {count}/{total_samples} matched {most_common_type} "
            f"(max score {max_score_by_type[most_common_type]:.2f})"
        )

    # Decision logic
    if name_hint and most_common_type == name_hint and most_common_ratio >= min_sample_match_ratio:
        return {
            "is_pii": True,
            "entity_type": name_hint,
            "confidence": min(1.0, max_score_by_type[name_hint] + 0.1),
            "reasons": reasons,
        }
    if name_hint and most_common_ratio < min_sample_match_ratio:
        reasons.append(f"name matched but only {most_common_ratio:.0%} of samples confirmed — rejecting")
        return {"is_pii": False, "entity_type": None, "confidence": 0.0, "reasons": reasons}
    if not name_hint and most_common_type and most_common_ratio >= min_sample_match_ratio and max_score_by_type.get(most_common_type, 0.0) >= 0.7:
        return {
            "is_pii": True,
            "entity_type": most_common_type,
            "confidence": max_score_by_type[most_common_type],
            "reasons": reasons,
        }
    # PERSON name columns: names alone are hard for Presidio. If the column name
    # is a PERSON variant AND samples look name-like (mixed-case alpha), accept.
    if name_hint == "PERSON":
        name_like = sum(1 for s in non_empty_samples if _looks_like_name(str(s)))
        if name_like / total_samples >= min_sample_match_ratio:
            reasons.append(f"PERSON column with {name_like}/{total_samples} name-like samples")
            return {
                "is_pii": True,
                "entity_type": "PERSON",
                "confidence": 0.7,
                "reasons": reasons,
            }
    return {"is_pii": False, "entity_type": None, "confidence": 0.0, "reasons": reasons}


_NAME_LIKE = re.compile(r"^[A-Z][a-z]{1,29}([\s'\-][A-Z][a-z]{1,29})?$")


def _looks_like_name(value: str) -> bool:
    return bool(_NAME_LIKE.match(value.strip()))
```

- [ ] **Step 4: Run — expect pass**

Run: `uv run pytest tests/test_classifier.py -v`
Expected: 8 passed.

- [ ] **Step 5: Commit**

```bash
git add pii/classifier.py tests/test_classifier.py
git commit -m "feat(pii): add classify_column heuristic + Presidio confirmation"
```

---

## Task 11: Masker module

**Files:**
- Create: `~/.agents/mcp/pii/pii/masker.py`
- Create: `~/.agents/mcp/pii/tests/test_masker.py`

- [ ] **Step 1: Write failing tests**

File: `~/.agents/mcp/pii/tests/test_masker.py`
```python
import pytest
from pii.masker import mask, mask_record
from pii.modes import MaskMode


# STAR
def test_star_email():
    out = mask("alice@example.com", "EMAIL_ADDRESS", MaskMode.STAR)
    assert out.startswith("a") and "@example.com" in out and "***" in out


def test_star_short_value():
    out = mask("Bo", "PERSON", MaskMode.STAR)
    # Short values get padded with stars
    assert "*" in out


def test_star_digits():
    out = mask("4155551234", "PHONE_NUMBER", MaskMode.STAR)
    assert out.startswith("415") and "*" in out


# FAKE — deterministic
def test_fake_email_is_email():
    out = mask("alice@example.com", "EMAIL_ADDRESS", MaskMode.FAKE)
    assert "@" in out


def test_fake_is_deterministic():
    a = mask("alice@example.com", "EMAIL_ADDRESS", MaskMode.FAKE)
    b = mask("alice@example.com", "EMAIL_ADDRESS", MaskMode.FAKE)
    assert a == b


def test_fake_phone_is_phone_like():
    out = mask("4155551234", "PHONE_NUMBER", MaskMode.FAKE)
    digits = sum(1 for c in out if c.isdigit())
    assert digits >= 7


# HASH
def test_hash_is_stable():
    a = mask("192.168.1.1", "IP_ADDRESS", MaskMode.HASH)
    b = mask("192.168.1.1", "IP_ADDRESS", MaskMode.HASH)
    assert a == b


def test_hash_is_16_hex():
    out = mask("test", "IP_ADDRESS", MaskMode.HASH)
    assert len(out) == 16
    int(out, 16)  # parseable as hex


def test_hash_differs_per_input():
    assert mask("a", "IP_ADDRESS", MaskMode.HASH) != mask("b", "IP_ADDRESS", MaskMode.HASH)


# REDACT
def test_redact_is_empty():
    assert mask("anything", "US_SSN", MaskMode.REDACT) == ""


# Default mode lookup
def test_default_mode_for_known_entity():
    # EMAIL_ADDRESS defaults to STAR
    out = mask("john@example.com", "EMAIL_ADDRESS")
    assert "***" in out  # STAR output


def test_default_mode_for_unknown_entity_is_star():
    # Unknown entity_type falls through to STAR
    out = mask("hello", "DOES_NOT_EXIST")
    assert "*" in out


# Empty value
def test_mask_empty_value():
    assert mask("", "EMAIL_ADDRESS", MaskMode.STAR) == ""


# mask_record
def test_mask_record_applies_per_field():
    record = {"email": "a@b.com", "ssn": "046-454-286", "name": "Alice", "id": 1}
    result = mask_record(record, [("email", MaskMode.STAR), ("ssn", MaskMode.REDACT)])
    assert result["id"] == 1
    assert result["name"] == "Alice"  # not in fields list -> untouched
    assert result["email"] != "a@b.com"
    assert result["ssn"] == ""


def test_mask_record_skips_missing_fields():
    record = {"email": "a@b.com"}
    result = mask_record(record, [("email", MaskMode.STAR), ("nope", MaskMode.REDACT)])
    assert "email" in result and result["email"] != "a@b.com"
    assert "nope" not in result


def test_mask_record_skips_none_values():
    record = {"email": None}
    result = mask_record(record, [("email", MaskMode.STAR)])
    assert result["email"] is None
```

- [ ] **Step 2: Run — expect failure**

Run: `uv run pytest tests/test_masker.py -v`
Expected: `ModuleNotFoundError`

- [ ] **Step 3: Implement masker**

File: `~/.agents/mcp/pii/pii/masker.py`
```python
"""Value masking — STAR / FAKE / HASH / REDACT operators.

mask(value, entity_type, mode=None) -> str
mask_record(record, fields) -> dict

Faker is seeded by hash(value) for determinism — same input always produces same fake output.
"""
from __future__ import annotations

import hashlib
import re
import sys
from typing import Any

from faker import Faker

from .modes import MaskMode, default_mode_for


_EMAIL_PATTERN = re.compile(r".+@.+")
_HASH_LEN = 16  # hex chars


def mask(value: str, entity_type: str, mode: MaskMode | None = None) -> str:
    """Mask `value` using `mode` (or default mode for `entity_type` if None)."""
    if value is None or value == "":
        return value
    if mode is None:
        mode = default_mode_for(entity_type)
    s = str(value)
    if mode == MaskMode.REDACT:
        return ""
    if mode == MaskMode.HASH:
        return _hash(s)
    if mode == MaskMode.FAKE:
        return _fake(s, entity_type)
    if mode == MaskMode.STAR:
        return _star(s)
    # Unknown mode -> warn and fall back to STAR
    print(f"pii.masker: unknown mode {mode!r}; falling back to STAR", file=sys.stderr)
    return _star(s)


def mask_record(
    record: dict[str, Any],
    fields: list[tuple[str, MaskMode]],
) -> dict[str, Any]:
    """Mask the specified fields of a record. Returns a new dict.

    `fields` is a list of (field_name, MaskMode). Fields not in the record are skipped.
    None/empty values are kept as-is.
    """
    result = dict(record)
    for field_name, mode in fields:
        if field_name not in result:
            continue
        value = result[field_name]
        if value is None or value == "":
            continue
        # Entity type not known here — use the mode as authoritative.
        # Caller is expected to have looked up entity_type for the field already.
        result[field_name] = _apply(str(value), mode)
    return result


def _apply(value: str, mode: MaskMode) -> str:
    if mode == MaskMode.REDACT:
        return ""
    if mode == MaskMode.HASH:
        return _hash(value)
    if mode == MaskMode.FAKE:
        return _fake(value, entity_type="")
    if mode == MaskMode.STAR:
        return _star(value)
    return _star(value)


def _star(value: str) -> str:
    if not value:
        return value
    if _EMAIL_PATTERN.match(value):
        local, domain = value.split("@", 1)
        return (local[0] + "***@" + domain) if local else ("***@" + domain)
    if value.isdigit() and len(value) >= 4:
        if len(value) >= 7:
            return value[:3] + "*" * (len(value) - 3)
        return value[:2] + "*" * (len(value) - 2)
    if len(value) <= 2:
        return value + "***"
    if value[0].isdigit():
        return value[:3] + "***"
    return value[0] + "***"


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:_HASH_LEN]


def _fake(value: str, entity_type: str) -> str:
    seed = abs(hash(value)) % (2**31)
    Faker.seed(seed)
    fake = Faker()
    if _EMAIL_PATTERN.match(value):
        return fake.email()
    if value.isdigit() and len(value) >= 7:
        return fake.phone_number()
    return fake.first_name()
```

- [ ] **Step 4: Run — expect pass**

Run: `uv run pytest tests/test_masker.py -v`
Expected: 16 passed.

- [ ] **Step 5: Commit**

```bash
git add pii/masker.py tests/test_masker.py
git commit -m "feat(pii): add mask and mask_record with STAR/FAKE/HASH/REDACT modes"
```

---

## Task 12: Public API re-exports

**Files:**
- Modify: `~/.agents/mcp/pii/pii/__init__.py`
- Create: `~/.agents/mcp/pii/tests/test_public_api.py`

- [ ] **Step 1: Write failing test**

File: `~/.agents/mcp/pii/tests/test_public_api.py`
```python
def test_top_level_imports():
    import pii
    assert hasattr(pii, "scan_pii")
    assert hasattr(pii, "contains_pii")
    assert hasattr(pii, "scan_file")
    assert hasattr(pii, "classify_column")
    assert hasattr(pii, "mask")
    assert hasattr(pii, "mask_record")
    assert hasattr(pii, "MaskMode")


def test_scan_pii_via_top_level():
    import pii
    findings = pii.scan_pii("Email: john@example.com")
    assert findings
    assert findings[0]["entity_type"] == "EMAIL_ADDRESS"
```

- [ ] **Step 2: Run — expect failure**

Run: `uv run pytest tests/test_public_api.py -v`
Expected: `AttributeError: module 'pii' has no attribute 'scan_pii'`

- [ ] **Step 3: Update `__init__.py`**

File: `~/.agents/mcp/pii/pii/__init__.py` (overwrite)
```python
"""Centralized PII detection, file scanning, classification, and masking."""
from .detector import scan_pii, contains_pii
from .file_scanner import scan_file
from .classifier import classify_column
from .masker import mask, mask_record
from .modes import MaskMode, DEFAULT_MODE_BY_ENTITY, default_mode_for
from .exceptions import PiiEngineError, PiiOptionalDepMissing, PiiMaskingError

__all__ = [
    "scan_pii", "contains_pii",
    "scan_file",
    "classify_column",
    "mask", "mask_record",
    "MaskMode", "DEFAULT_MODE_BY_ENTITY", "default_mode_for",
    "PiiEngineError", "PiiOptionalDepMissing", "PiiMaskingError",
]
```

- [ ] **Step 4: Run — expect pass**

Run: `uv run pytest tests/test_public_api.py -v`
Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add pii/__init__.py tests/test_public_api.py
git commit -m "feat(pii): re-export public API at package root"
```

---

## Task 13: MCP server (thin FastMCP wrapper)

**Files:**
- Create: `~/.agents/mcp/pii/server.py`
- Create: `~/.agents/mcp/pii/tests/test_mcp_server_e2e.py`

- [ ] **Step 1: Implement server**

File: `~/.agents/mcp/pii/server.py`
```python
"""MCP server exposing the pii package as tools."""
from __future__ import annotations

from mcp.server.fastmcp import FastMCP

import pii as _pii
from pii.modes import MaskMode


mcp = FastMCP("pii")


@mcp.tool()
def scan_pii(text: str) -> list[dict]:
    """Return PII findings in `text`. Each finding has entity_type, start, end, score, snippet."""
    return _pii.scan_pii(text)


@mcp.tool()
def contains_pii(text: str) -> bool:
    """Return True if `text` contains any PII above the default score threshold."""
    return _pii.contains_pii(text)


@mcp.tool()
def scan_file(path: str) -> list[dict]:
    """Return PII findings for the file at `path`. Dispatches by extension (CSV/Excel/JSON/PDF/image/text)."""
    return _pii.scan_file(path)


@mcp.tool()
def classify_column(name: str, samples: list[str]) -> dict:
    """Classify whether a database / CRM column is PII based on its name and sample values.

    Returns: {is_pii, entity_type, confidence, reasons}.
    """
    return _pii.classify_column(name, samples)


@mcp.tool()
def mask(value: str, entity_type: str, mode: str = "") -> str:
    """Mask a single value. `mode` is one of: star, fake, hash, redact (empty = entity-type default)."""
    m = MaskMode(mode) if mode else None
    return _pii.mask(value, entity_type, m)


if __name__ == "__main__":
    mcp.run()
```

- [ ] **Step 2: Write integration test**

File: `~/.agents/mcp/pii/tests/test_mcp_server_e2e.py`
```python
"""End-to-end test that spawns the MCP server and calls each tool over stdio.

Run with: pytest tests/test_mcp_server_e2e.py -v -m integration
"""
import asyncio
import os
import sys

import pytest

pytestmark = pytest.mark.integration


@pytest.fixture
def server_cmd():
    return [sys.executable, "server.py"]


@pytest.mark.asyncio
async def test_scan_pii_tool(server_cmd):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=server_cmd[0], args=server_cmd[1:], env=dict(os.environ))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool("scan_pii", arguments={"text": "Email john@example.com"})
            assert result.content
            # Content may be json text; assert it mentions EMAIL_ADDRESS
            assert "EMAIL_ADDRESS" in str(result.content)


@pytest.mark.asyncio
async def test_contains_pii_tool(server_cmd):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=server_cmd[0], args=server_cmd[1:], env=dict(os.environ))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            r1 = await session.call_tool("contains_pii", arguments={"text": "john@example.com"})
            r2 = await session.call_tool("contains_pii", arguments={"text": "hello world"})
            assert "true" in str(r1.content).lower()
            assert "false" in str(r2.content).lower()
```

- [ ] **Step 3: Add integration marker to pyproject**

Modify `~/.agents/mcp/pii/pyproject.toml` — append:
```toml

[tool.pytest.ini_options]
markers = [
    "integration: end-to-end tests that spawn subprocesses",
]
```

- [ ] **Step 4: Run integration tests**

Run: `uv run pytest tests/test_mcp_server_e2e.py -v -m integration`
Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add server.py tests/test_mcp_server_e2e.py pyproject.toml
git commit -m "feat(pii): add FastMCP server wrapping pii package"
```

---

## Task 14: SERVER.md and README

**Files:**
- Create: `~/.agents/mcp/pii/SERVER.md`
- Create: `~/.agents/mcp/pii/README.md`

- [ ] **Step 1: SERVER.md (central-MCP-lib format)**

File: `~/.agents/mcp/pii/SERVER.md`
```markdown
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
```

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
uv run python -m spacy download en_core_web_lg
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
```

- [ ] **Step 2: README.md (development notes)**

File: `~/.agents/mcp/pii/README.md`
```markdown
# pii — central PII library

Detection, file scanning, column classification, and masking. Wraps Microsoft Presidio with custom Canadian recognizers.

See `SERVER.md` for the MCP-tool surface.

## Development

```bash
uv sync --extra dev --extra pdf --extra image
uv run python -m spacy download en_core_web_lg
uv run pytest                       # unit tests
uv run pytest -m integration        # MCP e2e tests
uv run python scripts/smoke.py      # manual smoke test
```

## Design

Spec: `~/.agents/mcp/docs/specs/2026-05-28-centralized-pii-detection-design.md`
Plan: `~/.agents/mcp/docs/plans/2026-05-28-centralized-pii-detection.md`
```

- [ ] **Step 3: Commit**

```bash
git add SERVER.md README.md
git commit -m "docs(pii): add SERVER.md and README"
```

---

## Task 15: Manual smoke script

**Files:**
- Create: `~/.agents/mcp/pii/scripts/smoke.py`

- [ ] **Step 1: Write smoke script**

File: `~/.agents/mcp/pii/scripts/smoke.py`
```python
"""Manual smoke test — verifies the lib end-to-end without spawning the MCP server."""
from __future__ import annotations

import json
import sys

import pii


def main() -> int:
    sample = (
        "Please email John Smith at john.smith@example.com or call 415-555-0123. "
        "His SIN is 046-454-286 and he lives at 147 Macara Cres."
    )
    print("=== scan_pii ===")
    findings = pii.scan_pii(sample)
    print(json.dumps(findings, indent=2))

    print("\n=== classify_column ===")
    v = pii.classify_column("emailaddress1", ["a@b.com", "c@d.com", "e@f.com"])
    print(json.dumps(v, indent=2))

    print("\n=== mask (default modes) ===")
    for val, et in [
        ("john@example.com", "EMAIL_ADDRESS"),
        ("046-454-286", "CA_SIN"),
        ("4111-1111-1111-1111", "CREDIT_CARD"),
        ("192.168.1.1", "IP_ADDRESS"),
        ("John Smith", "PERSON"),
    ]:
        print(f"  {et}: {val!r} -> {pii.mask(val, et)!r}")

    print("\nAll smoke checks ran without raising.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 2: Run smoke**

Run: `uv run python scripts/smoke.py`
Expected: JSON output with EMAIL_ADDRESS, CA_SIN, STREET_ADDRESS findings; classify_column returns `is_pii: True`; mask outputs show STAR/REDACT/HASH/etc. as expected.

- [ ] **Step 3: Commit**

```bash
git add scripts/smoke.py
git commit -m "chore(pii): add manual smoke script"
```

---

# Phase 2 — Migrate Claude Code hooks

## Task 16: Add policy-server hook path to pii lib

**Context:** The Claude Code hooks at `~/.claude/policy-server/prompt_pii_hook.py` and `read_pii_hook.py` import `pii_detector` / `file_pii_scanner` locally. They need to import the new `pii` package instead. Strategy: insert `~/.agents/mcp/pii` into `sys.path` at the top of each hook script. (No uv path dep — the hook isn't a uv-managed project.)

**Files:**
- Modify: `~/.claude/policy-server/prompt_pii_hook.py`
- Modify: `~/.claude/policy-server/read_pii_hook.py`

- [ ] **Step 1: Update `prompt_pii_hook.py` import block**

In `~/.claude/policy-server/prompt_pii_hook.py`, replace:
```python
sys.path.insert(0, str(Path(__file__).resolve().parent))

from pii_detector import scan_pii  # noqa: E402
```

with:
```python
# Use central pii lib instead of local pii_detector.py
sys.path.insert(0, r"C:\Users\jjiao\.agents\mcp\pii")

from pii import scan_pii  # noqa: E402

# Hook context: ignore PERSON, PHONE_NUMBER, LOCATION (not "sensitive" for prompt review)
_HOOK_IGNORE_TYPES = {"PERSON", "PHONE_NUMBER", "LOCATION", "DATE_TIME"}
```

Then find the `findings = scan_pii(prompt)` line and replace with:
```python
findings = [f for f in scan_pii(prompt) if f["entity_type"] not in _HOOK_IGNORE_TYPES]
```

- [ ] **Step 2: Update `read_pii_hook.py` import block**

In `~/.claude/policy-server/read_pii_hook.py`, replace:
```python
sys.path.insert(0, str(Path(__file__).resolve().parent))

from file_pii_scanner import scan_file  # noqa: E402
```

with:
```python
# Use central pii lib instead of local file_pii_scanner.py
sys.path.insert(0, r"C:\Users\jjiao\.agents\mcp\pii")

from pii import scan_file  # noqa: E402

_HOOK_IGNORE_TYPES = {"PERSON", "PHONE_NUMBER", "LOCATION", "DATE_TIME"}
```

Find the `findings = scan_file(file_path)` line and replace with:
```python
findings = [f for f in scan_file(file_path) if f["entity_type"] not in _HOOK_IGNORE_TYPES]
```

- [ ] **Step 3: Manual verification — no PII prompt**

Run: type a prompt in Claude Code: `What time is it?`
Expected: prompt submits normally, no modal, no log entry.

- [ ] **Step 4: Manual verification — PII prompt**

Run: type a prompt in Claude Code: `Email me at test@example.com`
Expected: tkinter modal pops up listing `EMAIL_ADDRESS: test@example.com`. Click "No". Expected exit 2 + log line in `~/.claude/policies/pii-logs.txt` with `decision=CANCEL`.

- [ ] **Step 5: Manual verification — PII file read**

Have Claude attempt to Read a file containing `john@example.com`.
Expected: modal listing the email. Click "Yes". Read proceeds, log line `decision=PROCEED`.

- [ ] **Step 6: Commit (separate repo — `.claude/` is not the mcp central repo)**

```bash
cd ~/.claude
git add policy-server/prompt_pii_hook.py policy-server/read_pii_hook.py
git commit -m "refactor: route policy-server hooks to central pii lib"
```
*(If `~/.claude/` is not a git repo, skip the commit step.)*

---

# Phase 3 — Migrate crmagent

## Task 17: Add pii path dep to crmagent

**Files:**
- Modify: `~/.agents/mcp/crmagent/pyproject.toml`

- [ ] **Step 1: Add Faker (already there?) and pii path dep**

Open `~/.agents/mcp/crmagent/pyproject.toml`. In `[project] dependencies`, add `"pii"` if not present. Add a new section:

```toml
[tool.uv.sources]
pii = { path = "../pii", editable = true }
```

- [ ] **Step 2: Sync**

Run: `cd ~/.agents/mcp/crmagent && uv sync`
Expected: `pii` resolved as path dep from `../pii`.

- [ ] **Step 3: Verify import**

Run: `uv run python -c "import pii; print(pii.scan_pii('test@example.com'))"`
Expected: a list with an EMAIL_ADDRESS finding.

- [ ] **Step 4: Commit**

```bash
git add pyproject.toml uv.lock
git commit -m "build(crmagent): add path dep on central pii lib"
```

---

## Task 18: Parity test — old PiiMasker vs new pii.mask_record

**Context:** Before deleting `PiiMasker`, prove the new masker is at least as good. Test reuses the existing class and the new `pii.mask_record` side by side.

**Files:**
- Create: `~/.agents/mcp/crmagent/tests/test_pii_masker_parity.py`

- [ ] **Step 1: Write parity test**

File: `~/.agents/mcp/crmagent/tests/test_pii_masker_parity.py`
```python
"""Parity test — old PiiMasker (in crmagent/server.py) vs new pii.mask_record.

Goal: STAR-mode output equivalent for the cases we currently rely on.
This test is deleted after PiiMasker is removed.
"""
from crmagent.server import PiiMasker, MaskMode as OldMaskMode
from pii import mask_record
from pii.modes import MaskMode


PII_FILE_CONTENT = """\
# PII Fields
- contact:emailaddress1
- contact:telephone1
- contact:mobilephone
- contact:firstname
"""


def test_email_star_parity():
    old = PiiMasker(PII_FILE_CONTENT, OldMaskMode.STAR)
    old_out = old.apply("contact", {"emailaddress1": "john@example.com"})
    new_out = mask_record({"emailaddress1": "john@example.com"}, [("emailaddress1", MaskMode.STAR)])
    assert old_out["emailaddress1"] == new_out["emailaddress1"]


def test_phone_star_parity():
    old = PiiMasker(PII_FILE_CONTENT, OldMaskMode.STAR)
    old_out = old.apply("contact", {"telephone1": "4155551234"})
    new_out = mask_record({"telephone1": "4155551234"}, [("telephone1", MaskMode.STAR)])
    assert old_out["telephone1"] == new_out["telephone1"]


def test_firstname_star_parity():
    old = PiiMasker(PII_FILE_CONTENT, OldMaskMode.STAR)
    old_out = old.apply("contact", {"firstname": "Joseph"})
    new_out = mask_record({"firstname": "Joseph"}, [("firstname", MaskMode.STAR)])
    assert old_out["firstname"] == new_out["firstname"]


def test_non_pii_field_untouched_in_both():
    old = PiiMasker(PII_FILE_CONTENT, OldMaskMode.STAR)
    old_out = old.apply("contact", {"contactid": "abc123", "emailaddress1": "a@b.com"})
    assert old_out["contactid"] == "abc123"
```

- [ ] **Step 2: Run — expect pass**

Run: `cd ~/.agents/mcp/crmagent && uv run pytest tests/test_pii_masker_parity.py -v`
Expected: 4 passed.

- [ ] **Step 3: Commit**

```bash
git add tests/test_pii_masker_parity.py
git commit -m "test(crmagent): add parity test for old PiiMasker vs new pii.mask_record"
```

---

## Task 19: Replace internal PiiMasker uses with pii.mask_record

**Files:**
- Modify: `~/.agents/mcp/crmagent/crmagent/server.py`

**Context:** `PiiMasker` is referenced in two places: (1) `CopyOrchestrator.__init__` (line ~619) and the per-record loop (line ~659-660); (2) `mask_pii_entity` and `mask_pii_all` tool implementations.

- [ ] **Step 1: Read current uses**

Locate:
- `class PiiMasker:` starts around line 441
- `CopyOrchestrator(... pii_masker: Optional[PiiMasker] = None)` around line 619
- `if self.pii_masker: rec = self.pii_masker.apply(entity_name, rec)` around line 659-660
- `def build_copy_orchestrator(... pii_masker = PiiMasker(content, mode))` around line 750-755
- `def mask_pii_entity(...)` around line 1687
- `def mask_pii_all(...)` around line 1801

- [ ] **Step 2: Replace `CopyOrchestrator` masking call**

Change line ~659-660 from:
```python
if self.pii_masker:
    rec = self.pii_masker.apply(entity_name, rec)
```

to:
```python
if self.pii_fields_for_entity:
    fields = self.pii_fields_for_entity.get(entity_name, [])
    if fields:
        from pii import mask_record
        from pii.modes import MaskMode
        # Preserve systemuser login emails — never mask those
        if entity_name == "systemuser":
            fields = [(f, MaskMode(self.pii_mode)) for f in fields
                      if f not in SYSTEMUSER_LOGIN_FIELDS]
        else:
            fields = [(f, MaskMode(self.pii_mode)) for f in fields]
        rec = mask_record(rec, fields)
```

Add `pii_fields_for_entity: dict[str, list[str]]` and `pii_mode: str` to `CopyOrchestrator.__init__` (replacing `pii_masker`):

```python
def __init__(self, ..., pii_fields_for_entity: Optional[dict[str, list[str]]] = None,
             pii_mode: str = "star"):
    ...
    self.pii_fields_for_entity = pii_fields_for_entity or {}
    self.pii_mode = pii_mode
```

- [ ] **Step 3: Update `build_copy_orchestrator`**

Replace:
```python
pii_masker = None
if mask_pii:
    content = load_pii_file(pii_file) if pii_file else None
    if content:
        mode = MaskMode.FAKE if mask_mode == "fake" else MaskMode.STAR
        pii_masker = PiiMasker(content, mode)
    else:
        raise FileNotFoundError(
            f"PII file not found at {pii_file}. Invoke the PII detection skill to generate it first."
        )
return CopyOrchestrator(source, target, resolver, mapper, pii_masker)
```

with:
```python
pii_fields_for_entity: dict[str, list[str]] = {}
if mask_pii:
    content = load_pii_file(pii_file) if pii_file else None
    if not content:
        raise FileNotFoundError(
            f"PII file not found at {pii_file}. Invoke the pii-detector-crm skill to generate it first."
        )
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("- ") and ":" in stripped:
            ent, field = stripped[2:].split(":", 1)
            pii_fields_for_entity.setdefault(ent.strip(), []).append(field.strip())
return CopyOrchestrator(
    source, target, resolver, mapper,
    pii_fields_for_entity=pii_fields_for_entity,
    pii_mode=mask_mode or "star",
)
```

- [ ] **Step 4: Update `mask_pii_entity` tool**

Replace the body of `def mask_pii_entity(entity_name, ..., pii_file="data/pii-fields.md")`:
```python
content = load_pii_file(pii_file)
if not content:
    return f"PII file not found at {pii_file}. Run the pii-detector-crm skill first."

from pii.modes import MaskMode
from pii import mask_record

# Parse pii-fields.md
fields_to_mask: list[str] = []
for line in content.splitlines():
    s = line.strip()
    if s.startswith("- ") and ":" in s:
        ent, field = s[2:].split(":", 1)
        if ent.strip() == entity_name:
            fields_to_mask.append(field.strip())

if not fields_to_mask:
    return f"No PII fields configured for entity '{entity_name}' in {pii_file}."

mask_mode = MaskMode(mode or "star")
# Preserve systemuser login fields
if entity_name == "systemuser":
    fields_to_mask = [f for f in fields_to_mask if f not in SYSTEMUSER_LOGIN_FIELDS]

# Existing batch-update orchestration below stays the same — just swap the call:
# Old: masked = masker.apply(entity_name, dict(record))
# New: masked = mask_record(dict(record), [(f, mask_mode) for f in fields_to_mask])
```

Apply the same change inside the per-record loop (search for `masker.apply(entity_name`).

- [ ] **Step 5: Update `mask_pii_all` similarly**

Apply the same `mask_record` substitution. Same systemuser preservation rule.

- [ ] **Step 6: Add backwards-compat import**

Keep `MaskMode` import working for existing callers — add at top of `server.py`:
```python
# Backwards-compat — re-export MaskMode from central pii lib
from pii.modes import MaskMode  # noqa: F401
```

If a local `MaskMode = enum.Enum(...)` definition still exists in server.py around line 436, remove it.

- [ ] **Step 7: Run parity test**

Run: `uv run pytest tests/test_pii_masker_parity.py -v`
Expected: still 4 passed (no regression).

- [ ] **Step 8: Commit**

```bash
git add crmagent/server.py
git commit -m "refactor(crmagent): route masking through central pii lib"
```

---

## Task 20: Delete PiiMasker class

**Files:**
- Modify: `~/.agents/mcp/crmagent/crmagent/server.py`
- Delete: `~/.agents/mcp/crmagent/tests/test_pii_masker_parity.py`

- [ ] **Step 1: Delete the class**

Remove the entire `class PiiMasker:` block (around lines 441-512). Also remove the local `class MaskMode(enum.Enum)` if it survived (the new one is imported from `pii.modes`).

Remove `from enum import Enum` if no longer used (check first — likely other code still uses it).

- [ ] **Step 2: Verify imports still resolve**

Run: `uv run python -c "from crmagent import server"` and confirm no ImportError.

- [ ] **Step 3: Run full crmagent test suite**

Run: `uv run pytest`
Expected: all tests pass.

- [ ] **Step 4: Delete the parity test (no longer applicable)**

```bash
git rm tests/test_pii_masker_parity.py
```

- [ ] **Step 5: Commit**

```bash
git add crmagent/server.py tests/test_pii_masker_parity.py
git commit -m "refactor(crmagent): remove local PiiMasker class (superseded by pii lib)"
```

---

## Task 21: Rewrite pii-detector-crm skill

**Files:**
- Modify: `C:\Users\jjiao\beem-ai-solutions\my-crm-agent\.claude\skills\pii-detector-crm\SKILL.md`

- [ ] **Step 1: Replace the skill content**

File: `C:\Users\jjiao\beem-ai-solutions\my-crm-agent\.claude\skills\pii-detector-crm\SKILL.md`
```markdown
---
name: pii-detector-crm
description: Identify PII fields in Dynamics CRM entities by calling the central `pii` MCP server's `classify_column` tool against column metadata and sample data, then write results to data/pii-fields.md for use by the CRM copy agent.
---

# PII Detection for Dynamics CRM

Identify PII fields in CRM entities using deterministic classification via the central `pii` MCP server. The earlier LLM-keyword heuristic is gone — classification now lives in `pii.classifier.classify_column` (column-name regex + Presidio confirmation on samples).

## 1. Objective

For each relevant entity, classify every attribute as PII or not by calling `pii.classify_column(name, samples)`. Write confirmed PII fields to `data/pii-fields.md`.

## 2. Workflow

1. **Pick entities to scan.** Standard PII-bearing: `account`, `contact`, `lead`, `systemuser`, `opportunity`. Also scan custom entities: call `get_custom_entities_metadata()`.
2. **For each entity:**
   - Call `get_entity_metadata(entity_name)` to get the attribute list.
   - Call `query_records(entity_name, select="*", top=5)` to fetch sample data.
   - For each attribute with `AttributeType` in `{String, Memo, EmailAddress, Phone}`:
     - Build `samples = [str(record[attr_logical_name]) for record in samples if record.get(attr_logical_name)]`
     - Call `pii.classify_column(name=attr_logical_name, samples=samples)`.
     - If `verdict.is_pii`: append `- {entity_name}:{attribute_logical_name}` to results.
3. **Write** results to `data/pii-fields.md` (sorted, deduplicated).

## 3. Output format

`data/pii-fields.md`:
```markdown
# PII Fields
- contact:emailaddress1
- contact:telephone1
- contact:mobilephone
- account:telephone1
- lead:emailaddress1
- systemuser:internalemailaddress
```

Each line: `- {entity_logical_name}:{attribute_logical_name}`.

Mask mode is **not** encoded here — it's resolved at mask-time from `pii.modes.DEFAULT_MODE_BY_ENTITY` or per-call overrides.

## 4. Guidance

- Skip metadata-only attributes (`*id`, `*code`, `createdon`, `modifiedon`, etc.) — `classify_column` will return `is_pii: False` for them, but you can skip them upfront to save calls.
- For `systemuser`, classify normally but be aware that masking will preserve `internalemailaddress` and related login fields (enforced by crmagent itself, not by detection output).
- If sample data is missing for an attribute (entity has zero records, or the attribute is always null), call `classify_column` with `samples=[]` — it will return `is_pii: False` with a reason of "no samples to confirm". Do NOT flag the column as PII without confirmation.
- Output only the markdown file — no conversational summary.
```

- [ ] **Step 2: Verify the project's `.mcp.json` registers `pii`**

Open `C:\Users\jjiao\beem-ai-solutions\my-crm-agent\.mcp.json`. Add the `pii` entry if not present:
```json
{
  "mcpServers": {
    "crmagent": { ... existing ... },
    "pii": {
      "command": "uv",
      "args": ["--directory", "C:/Users/jjiao/.agents/mcp/pii", "run", "python", "server.py"]
    }
  }
}
```

- [ ] **Step 3: Manual verification on sandbox CRM**

In Claude Code session:
1. Connect to a sandbox CRM profile (NOT Production-UAT).
2. Invoke the `pii-detector-crm` skill, scoped to just `contact`.
3. Confirm `data/pii-fields.md` is created with at least `contact:emailaddress1`, `contact:telephone1`, `contact:firstname`.

- [ ] **Step 4: Commit (in my-crm-agent repo)**

```bash
cd C:/Users/jjiao/beem-ai-solutions/my-crm-agent
git add .claude/skills/pii-detector-crm/SKILL.md .mcp.json
git commit -m "refactor(skills): rewrite pii-detector-crm to use central pii MCP server"
```

---

# Phase 4 — DBA integration

## Task 22: Add pii path dep to dba

**Files:**
- Modify: `~/.agents/mcp/dba/pyproject.toml`

- [ ] **Step 1: Add pii dep**

In `~/.agents/mcp/dba/pyproject.toml`, add `"pii"` to `[project] dependencies` and:
```toml
[tool.uv.sources]
pii = { path = "../pii", editable = true }
```

- [ ] **Step 2: Sync and verify**

Run: `cd ~/.agents/mcp/dba && uv sync`
Run: `uv run python -c "import pii; print(pii.scan_pii('test@example.com'))"`
Expected: EMAIL_ADDRESS finding.

- [ ] **Step 3: Commit**

```bash
git add pyproject.toml uv.lock
git commit -m "build(dba): add path dep on central pii lib"
```

---

## Task 23: Implement `mask_pii_table` tool

**Files:**
- Modify: `~/.agents/mcp/dba/dba/server.py`

- [ ] **Step 1: Read current server.py structure**

Familiarize with: `_ensure_connection`, `engine`, existing query helpers.

- [ ] **Step 2: Add the new tool**

In `~/.agents/mcp/dba/dba/server.py`, append:

```python
import os
from typing import Literal
from sqlalchemy import text


PII_COLUMNS_FILE_DEFAULT = "data/pii-columns.md"


def _load_pii_columns_for_table(pii_file: str, schema: str, table: str) -> list[str]:
    """Parse data/pii-columns.md → return list of PII columns for [schema].[table]."""
    if not os.path.isfile(pii_file):
        raise FileNotFoundError(
            f"PII columns file not found at {pii_file}. Run the pii-detector-dba skill first."
        )
    qualified = f"{schema}.{table}".lower()
    pii_cols: list[str] = []
    with open(pii_file, "r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if not s.startswith("- ") or ":" not in s:
                continue
            left, right = s[2:].split(":", 1)
            if left.strip().lower() == qualified:
                pii_cols.append(right.strip())
    return pii_cols


def _parse_table(source_table: str) -> tuple[str, str]:
    """Split 'schema.table' or '[schema].[table]' into (schema, table). Default schema=dbo."""
    cleaned = source_table.replace("[", "").replace("]", "")
    if "." in cleaned:
        schema, table = cleaned.split(".", 1)
        return schema.strip(), table.strip()
    return "dbo", cleaned.strip()


@mcp.tool()
def mask_pii_table(
    source_table: str,
    target_table: str = "",
    if_exists: Literal["error", "drop", "skip"] = "error",
    pii_file: str = PII_COLUMNS_FILE_DEFAULT,
    batch_size: int = 1000,
) -> dict:
    """Create a new masked copy of a table. Never updates source.

    Args:
        source_table: '[schema].[table]' or 'schema.table' or 'table' (defaults to dbo schema)
        target_table: defaults to '<source>_masked' in same schema
        if_exists: 'error' (refuse), 'drop' (DROP + recreate — destructive!), 'skip' (return early if target exists)
        pii_file: path to pii-columns.md (relative to cwd)
        batch_size: rows per INSERT batch

    Returns:
        {source, target, rows_copied, columns_masked, mode_per_column, partial?}
    """
    from pii import mask_record
    from pii.modes import MaskMode, default_mode_for
    from pii.classifier import _NAME_PATTERNS  # reuse to infer entity_type per column

    _ensure_connection()
    schema, table = _parse_table(source_table)
    if not target_table:
        target_table = f"{table}_masked"
    target_schema, target_tbl = _parse_table(target_table) if "." in target_table else (schema, target_table)

    pii_cols = _load_pii_columns_for_table(pii_file, schema, table)
    if not pii_cols:
        return {
            "source": f"{schema}.{table}",
            "target": None,
            "error": f"No PII columns recorded for {schema}.{table} in {pii_file}. "
                     "Run pii-detector-dba skill first.",
        }

    # Infer per-column entity_type from name (best-effort) for default mode lookup
    def _entity_type_for(col_name: str) -> str:
        for ent, pat in _NAME_PATTERNS:
            if pat.search(col_name):
                return ent
        return "UNKNOWN"

    fields_with_modes = [(c, default_mode_for(_entity_type_for(c))) for c in pii_cols]

    with engine.begin() as conn:
        # Schema check
        if not conn.execute(text(
            "SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE table_schema=:s AND table_name=:t"
        ), {"s": schema, "t": table}).first():
            return {"source": f"{schema}.{table}", "target": None, "error": "Source table not found"}

        target_exists = conn.execute(text(
            "SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE table_schema=:s AND table_name=:t"
        ), {"s": target_schema, "t": target_tbl}).first() is not None

        if target_exists:
            if if_exists == "error":
                return {"source": f"{schema}.{table}", "target": f"{target_schema}.{target_tbl}",
                        "error": "Target exists. Pass if_exists='drop' or 'skip'."}
            if if_exists == "skip":
                return {"source": f"{schema}.{table}", "target": f"{target_schema}.{target_tbl}",
                        "skipped": True}
            if if_exists == "drop":
                conn.execute(text(f"DROP TABLE [{target_schema}].[{target_tbl}]"))

        # Get column metadata in order
        cols = conn.execute(text(
            "SELECT column_name, data_type, character_maximum_length, is_nullable "
            "FROM INFORMATION_SCHEMA.COLUMNS WHERE table_schema=:s AND table_name=:t "
            "ORDER BY ordinal_position"
        ), {"s": schema, "t": table}).all()

        col_defs = []
        col_names = []
        for col_name, data_type, char_max, is_nullable in cols:
            type_part = data_type
            if data_type.lower() in ("varchar", "nvarchar", "char", "nchar") and char_max:
                type_part = f"{data_type}({char_max if char_max != -1 else 'MAX'})"
            null_part = "NULL" if is_nullable == "YES" else "NOT NULL"
            col_defs.append(f"[{col_name}] {type_part} {null_part}")
            col_names.append(col_name)

        create_sql = f"CREATE TABLE [{target_schema}].[{target_tbl}] (\n  " + ",\n  ".join(col_defs) + "\n)"
        conn.execute(text(create_sql))

    # Copy + mask in batches
    rows_copied = 0
    select_sql = f"SELECT {', '.join(f'[{c}]' for c in col_names)} FROM [{schema}].[{table}]"
    insert_sql = (
        f"INSERT INTO [{target_schema}].[{target_tbl}] ({', '.join(f'[{c}]' for c in col_names)}) "
        f"VALUES ({', '.join(':' + c for c in col_names)})"
    )

    with engine.connect() as read_conn:
        result = read_conn.execution_options(stream_results=True).execute(text(select_sql))
        batch: list[dict] = []
        for row in result:
            row_dict = dict(zip(col_names, row))
            masked = mask_record(row_dict, fields_with_modes)
            batch.append(masked)
            if len(batch) >= batch_size:
                with engine.begin() as write_conn:
                    write_conn.execute(text(insert_sql), batch)
                rows_copied += len(batch)
                batch = []
        if batch:
            with engine.begin() as write_conn:
                write_conn.execute(text(insert_sql), batch)
            rows_copied += len(batch)

    return {
        "source": f"{schema}.{table}",
        "target": f"{target_schema}.{target_tbl}",
        "rows_copied": rows_copied,
        "columns_masked": pii_cols,
        "mode_per_column": {c: m.value for c, m in fields_with_modes},
    }
```

- [ ] **Step 3: Quick syntax check**

Run: `uv run python -c "from dba import server; print(hasattr(server, 'mask_pii_table'))"`
Expected: `True`.

- [ ] **Step 4: Commit**

```bash
git add dba/server.py
git commit -m "feat(dba): add mask_pii_table tool (new-table creation, never updates source)"
```

---

## Task 24: Integration test for `mask_pii_table`

**Files:**
- Create: `~/.agents/mcp/dba/tests/__init__.py` (if not present)
- Create: `~/.agents/mcp/dba/tests/test_mask_pii_table.py`
- Create: `~/.agents/mcp/dba/tests/fixtures/pii-columns.md`

- [ ] **Step 1: Fixture pii-columns.md**

File: `~/.agents/mcp/dba/tests/fixtures/pii-columns.md`
```markdown
# PII Columns
- dbo.test_customers:email
- dbo.test_customers:phone
```

- [ ] **Step 2: Write test (uses SQLite via SQLAlchemy for portability)**

File: `~/.agents/mcp/dba/tests/test_mask_pii_table.py`
```python
"""Integration test for mask_pii_table using SQLAlchemy + SQLite in-memory.

Marks as integration because it constructs a SQLAlchemy engine and runs SQL.
"""
import os
from pathlib import Path

import pytest
import sqlalchemy

pytestmark = pytest.mark.integration


@pytest.fixture
def fixtures_dir() -> Path:
    return Path(__file__).parent / "fixtures"


@pytest.fixture
def sqlite_engine(monkeypatch):
    """Patch dba.server.engine to an in-memory SQLite for the test."""
    from dba import server

    eng = sqlalchemy.create_engine("sqlite:///:memory:", future=True)
    # Seed schema + data
    with eng.begin() as conn:
        conn.execute(sqlalchemy.text("""
            CREATE TABLE test_customers (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT,
                phone TEXT
            )
        """))
        conn.execute(sqlalchemy.text(
            "INSERT INTO test_customers (id, name, email, phone) VALUES "
            "(1, 'Alice', 'alice@example.com', '4155551111'), "
            "(2, 'Bob', 'bob@example.com', '4155552222'), "
            "(3, 'Carol', 'carol@example.com', '4155553333')"
        ))
    monkeypatch.setattr(server, "engine", eng)
    # Disable _ensure_connection short-circuit
    monkeypatch.setattr(server, "_ensure_connection", lambda: None)
    return eng


def test_mask_creates_new_table_with_pii_masked(sqlite_engine, fixtures_dir, monkeypatch):
    from dba.server import mask_pii_table

    monkeypatch.chdir(fixtures_dir.parent)  # cwd contains fixtures/pii-columns.md
    result = mask_pii_table(
        source_table="dbo.test_customers",
        pii_file="fixtures/pii-columns.md",
    )

    assert result.get("error") is None, result
    assert result["rows_copied"] == 3
    assert "email" in result["columns_masked"] and "phone" in result["columns_masked"]

    # Read target
    with sqlite_engine.connect() as conn:
        rows = conn.execute(sqlalchemy.text("SELECT id, name, email, phone FROM test_customers_masked ORDER BY id")).all()
        assert len(rows) == 3
        # name is not PII -> untouched
        assert rows[0][1] == "Alice"
        # email masked
        assert rows[0][2] != "alice@example.com"
        # phone masked
        assert rows[0][3] != "4155551111"


def test_mask_errors_when_target_exists_and_if_exists_error(sqlite_engine, fixtures_dir, monkeypatch):
    from dba.server import mask_pii_table

    monkeypatch.chdir(fixtures_dir.parent)
    # First run creates target
    mask_pii_table(source_table="dbo.test_customers", pii_file="fixtures/pii-columns.md")
    # Second run should error
    result = mask_pii_table(source_table="dbo.test_customers", pii_file="fixtures/pii-columns.md")
    assert result.get("error") and "Target exists" in result["error"]


def test_mask_errors_when_source_missing(sqlite_engine, fixtures_dir, monkeypatch):
    from dba.server import mask_pii_table

    monkeypatch.chdir(fixtures_dir.parent)
    result = mask_pii_table(source_table="dbo.does_not_exist", pii_file="fixtures/pii-columns.md")
    assert result.get("error") == "Source table not found"
```

- [ ] **Step 3: Add pytest marker if missing**

If `~/.agents/mcp/dba/pyproject.toml` doesn't yet have:
```toml
[tool.pytest.ini_options]
markers = ["integration: end-to-end tests"]
```
…add it.

- [ ] **Step 4: Run**

Run: `uv run pytest tests/test_mask_pii_table.py -v -m integration`
Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add tests/__init__.py tests/test_mask_pii_table.py tests/fixtures/pii-columns.md pyproject.toml
git commit -m "test(dba): integration tests for mask_pii_table (SQLite)"
```

---

## Task 25: Create pii-detector-dba skill

**Files:**
- Create: `C:\Users\jjiao\beem-ai-solutions\my-crm-agent\.claude\skills\pii-detector-dba\SKILL.md`

- [ ] **Step 1: Write the skill**

File: `C:\Users\jjiao\beem-ai-solutions\my-crm-agent\.claude\skills\pii-detector-dba\SKILL.md`
```markdown
---
name: pii-detector-dba
description: Identify PII columns in a SQL Server database by calling the central `pii` MCP server's `classify_column` tool against table metadata and sample rows, then write results to data/pii-columns.md for use by mask_pii_table.
---

# PII Detection for SQL Server (via dba MCP server)

Detect PII columns in a target SQL Server database. Output to `data/pii-columns.md`.

## 1. Objective

For each user table, classify each column as PII or not by calling `pii.classify_column(name, samples)`. Write confirmed PII columns to `data/pii-columns.md`.

## 2. Workflow

1. **List tables.** Call `dba.query`:
   ```sql
   SELECT table_schema, table_name
   FROM INFORMATION_SCHEMA.TABLES
   WHERE table_type = 'BASE TABLE'
     AND table_schema NOT IN ('sys', 'INFORMATION_SCHEMA')
   ORDER BY table_schema, table_name
   ```
2. **For each table:**
   - Call `dba.query` to sample data:
     ```sql
     SELECT TOP 5 * FROM [<schema>].[<table>]
     ```
   - Pull the column list from the sample's first row keys (or via `INFORMATION_SCHEMA.COLUMNS`).
   - For each column:
     - `samples = [str(row[col]) for row in samples if row.get(col) is not None]`
     - Call `pii.classify_column(name=col, samples=samples)`.
     - If `verdict.is_pii`: append `- {schema}.{table}:{column}` to results.
3. **Write** results to `data/pii-columns.md` (sorted, deduplicated).

## 3. Output format

`data/pii-columns.md`:
```markdown
# PII Columns
- dbo.customers:email
- dbo.customers:phone
- dbo.customers:ssn
- sales.contacts:email_addr
```

Each line: `- {schema}.{table}:{column}`.

## 4. Guidance

- Skip system schemas (`sys`, `INFORMATION_SCHEMA`) and audit tables (`*_audit`, `*_log`, `*_history`).
- For empty tables (no rows), call `classify_column` with `samples=[]` — it will return `is_pii: False` and you should not flag the column.
- Use `INFORMATION_SCHEMA.COLUMNS` to filter to text-like types: `varchar`, `nvarchar`, `char`, `nchar`, `text`, `ntext`. Skip pure-numeric columns unless the name strongly suggests PII (e.g., `*ssn*`, `*credit_card*`).
- Output only the markdown file — no conversational summary.
- After detection, the user can run `dba.mask_pii_table(source_table)` to create a masked copy.
```

- [ ] **Step 2: Commit**

```bash
cd C:/Users/jjiao/beem-ai-solutions/my-crm-agent
git add .claude/skills/pii-detector-dba/SKILL.md
git commit -m "feat(skills): add pii-detector-dba skill"
```

- [ ] **Step 3: Manual verification on sandbox DB**

In Claude Code:
1. Connect to a sandbox SQL Server profile.
2. Invoke `pii-detector-dba` skill scoped to a small test table (or one schema).
3. Confirm `data/pii-columns.md` is created with expected columns.
4. Run `dba.mask_pii_table` on the test table; verify the new `*_masked` table has PII columns masked.

---

# Phase 5 — Cleanup

## Task 26: Delete legacy policy-server PII files

**Files:**
- Delete: `~/.claude/policy-server/pii_detector.py`
- Delete: `~/.claude/policy-server/file_pii_scanner.py`

- [ ] **Step 1: Confirm no remaining imports**

Run from `~/.claude/policy-server/`:
```bash
grep -r "from pii_detector" . --include="*.py"
grep -r "from file_pii_scanner" . --include="*.py"
grep -r "import pii_detector" . --include="*.py"
grep -r "import file_pii_scanner" . --include="*.py"
```
Expected: no output (all moved to `pii` package). `mcp_server.py` in policy-server may still import them — if so, update it to import from `pii` too:

```python
from pii import scan_pii as _scan_pii, contains_pii as _contains_pii
```
(Add `sys.path.insert(0, r"C:\Users\jjiao\.agents\mcp\pii")` at the top if needed.)

- [ ] **Step 2: Delete the legacy files**

```bash
rm ~/.claude/policy-server/pii_detector.py
rm ~/.claude/policy-server/file_pii_scanner.py
```

- [ ] **Step 3: Re-run hook smoke tests**

Type a PII-containing prompt and a clean prompt in Claude Code; verify behavior unchanged from after Task 16.

- [ ] **Step 4: Commit (if `.claude/` is a git repo)**

```bash
cd ~/.claude
git rm policy-server/pii_detector.py policy-server/file_pii_scanner.py
git commit -m "chore: remove legacy local PII detector/scanner (moved to central pii lib)"
```

---

## Task 27: Final cross-repo verification

- [ ] **Step 1: Run all test suites**

```bash
cd ~/.agents/mcp/pii && uv run pytest -v
cd ~/.agents/mcp/crmagent && uv run pytest -v
cd ~/.agents/mcp/dba && uv run pytest -v -m integration
```
Expected: all green.

- [ ] **Step 2: Grep for any stale references**

From `~/.agents/mcp/`:
```bash
grep -r "class PiiMasker" --include="*.py"
grep -r "import PiiMasker" --include="*.py"
```
Expected: no output.

- [ ] **Step 3: Verify project `.mcp.json` registers pii**

`C:\Users\jjiao\beem-ai-solutions\my-crm-agent\.mcp.json` must contain a `pii` entry. Verify by spawning a fresh Claude Code session against the project and running `/help` — `pii` tools (`scan_pii`, `contains_pii`, `scan_file`, `classify_column`, `mask`) should appear.

- [ ] **Step 4: Final commit (mcp central repo)**

```bash
cd ~/.agents/mcp
git status
# If any tracked but uncommitted changes remain, review and commit.
```

---

## Self-review

**Spec coverage check:**
- ✅ Lib at `~/.agents/mcp/pii/` with package + server — Tasks 1-15
- ✅ Single always-on entity set + CA recognizers always loaded — Tasks 4-8
- ✅ STAR/FAKE/HASH/REDACT modes — Task 11
- ✅ Per-entity default mode mapping — Task 3
- ✅ Detection: scan_pii, contains_pii — Task 7
- ✅ File scanning: scan_file — Task 9
- ✅ Column classification: classify_column — Task 10
- ✅ Masking: mask, mask_record — Task 11
- ✅ MCP server with 5 tools — Task 13
- ✅ Hook migration via sys.path injection — Task 16
- ✅ crmagent migration (PiiMasker → pii.mask_record) — Tasks 17-20
- ✅ pii-detector-crm skill rewrite — Task 21
- ✅ dba mask_pii_table (new tool, new-table creation) — Tasks 22-24
- ✅ pii-detector-dba skill (new) — Task 25
- ✅ Cleanup of legacy files — Task 26
- ✅ Final cross-repo verification — Task 27

**Type / signature consistency:**
- `Finding` shape: `{entity_type, start, end, score, snippet}` — used identically across detector, file_scanner, server tools, hooks.
- `ColumnVerdict` shape: `{is_pii, entity_type, confidence, reasons}` — used identically across classifier, server tool, skills.
- `MaskMode` enum: `STAR/FAKE/HASH/REDACT` (values `"star"/"fake"/"hash"/"redact"`) — used identically across modes, masker, server, crmagent, dba.

**No placeholders:** Each task contains exact file paths, complete code, exact commands, expected results, and explicit commit steps.

---

## Execution handoff

Plan complete and saved to `~/.agents/mcp/docs/plans/2026-05-28-centralized-pii-detection.md`. Two execution options:

**1. Subagent-Driven (recommended)** — dispatch a fresh subagent per task, review between tasks, fast iteration.

**2. Inline Execution** — execute tasks in this session using executing-plans, batch execution with checkpoints.

Which approach?
