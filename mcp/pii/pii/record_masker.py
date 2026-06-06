"""Higher-level masking for free text and record sets.

Two entry points used by data-source consumers (crmagent, dba, ...) to guarantee
PII is masked *before* it leaves the tool boundary:

    redact_text(text)               -> str   : span-redact PII inside free text
    redact_records(records)         -> list  : auto-classify columns + redact a list
                                               of record dicts (recurses into nested
                                               lists/dicts)

Determination is delegated to the pii lib itself:
  - structured columns  -> classify_column(name, samples) decides the entity type,
                           then every value of a PII column is whole-value masked;
  - free-text columns   -> each value is span-redacted via scan_pii + mask;
  - nested values       -> recursed, with strings span-redacted.

Masking mode per entity type comes from modes.default_mode_for (STAR for
email/phone/name, REDACT for SSN/SIN/card, HASH for IP), overridable via
`mode_overrides={entity_type: MaskMode}`.
"""
from __future__ import annotations

from typing import Any

from .classifier import classify_column
from .detector import scan_pii
from .masker import mask
from .modes import MaskMode, default_mode_for


def _mode_for(entity_type: str, mode_overrides: dict[str, MaskMode] | None) -> MaskMode:
    if mode_overrides and entity_type in mode_overrides:
        return mode_overrides[entity_type]
    return default_mode_for(entity_type)


def redact_text(text: str, mode_overrides: dict[str, MaskMode] | None = None) -> str:
    """Scan free text and replace each detected PII span with its masked form.

    Non-string / empty input is returned unchanged. Overlapping findings are
    resolved by keeping the right-most (spans are applied right-to-left so earlier
    indices stay valid).
    """
    if not text or not str(text).strip():
        return text
    s = str(text)
    findings = scan_pii(s)
    if not findings:
        return text

    # Merge overlapping spans so a sub-span (e.g. a domain inside an email) can't
    # leave the rest of the PII exposed. Each merged interval keeps the entity
    # type of its highest-scoring finding.
    ordered = sorted(findings, key=lambda f: (f["start"], -f["end"]))
    merged: list[dict[str, Any]] = []
    for f in ordered:
        iv = {"start": f["start"], "end": f["end"], "et": f["entity_type"], "score": f.get("score", 0.0)}
        if merged and iv["start"] <= merged[-1]["end"]:
            last = merged[-1]
            last["end"] = max(last["end"], iv["end"])
            if iv["score"] > last["score"]:
                last["et"], last["score"] = iv["et"], iv["score"]
        else:
            merged.append(iv)

    # Apply right-to-left so earlier indices stay valid as lengths change.
    for iv in sorted(merged, key=lambda x: x["start"], reverse=True):
        start, end, et = iv["start"], iv["end"], iv["et"]
        s = s[:start] + mask(s[start:end], et, _mode_for(et, mode_overrides)) + s[end:]
    return s


def redact_records(
    records: list[Any],
    sample_size: int = 25,
    freetext_min_len: int = 30,
    mode_overrides: dict[str, MaskMode] | None = None,
    skip_fields: set[str] | list[str] | None = None,
) -> list[Any]:
    """Mask a list of record dicts. Returns a new list; input is not mutated.

    Per top-level string column (sampled up to `sample_size` values):
      - long columns (avg length >= `freetext_min_len`) are span-redacted, so an
        email/name embedded in a narrative is masked in place rather than the
        whole field being treated as one PII value;
      - shorter columns are classified via classify_column — PII columns are
        whole-value masked (the entity type drives the mode).
    `skip_fields` (case-insensitive) are preserved verbatim — pass system / audit
    columns (createdon, modifiedon, statecode, ...) so timestamps and codes are
    not mistaken for DATE_TIME / numeric PII. Nested lists/dicts are recursed and
    their strings span-redacted.
    """
    if not records:
        return records

    skip = {f.lower() for f in (skip_fields or ())}

    # --- collect samples per top-level string column (skip-fields excluded) ---
    samples: dict[str, list[str]] = {}
    for rec in records:
        if not isinstance(rec, dict):
            continue
        for key, val in rec.items():
            if key.lower() in skip:
                continue
            if isinstance(val, str) and val.strip():
                bucket = samples.setdefault(key, [])
                if len(bucket) < sample_size:
                    bucket.append(val)

    # --- decide per column: free-text (span-redact) vs structured PII (whole-mask) ---
    pii_cols: dict[str, tuple[str, MaskMode]] = {}   # field -> (entity_type, mode)
    freetext_cols: set[str] = set()
    for field, vals in samples.items():
        avg_len = sum(len(v) for v in vals) / len(vals)
        if avg_len >= freetext_min_len:
            freetext_cols.add(field)
            continue
        res = classify_column(field, vals)
        if res.get("is_pii") and res.get("entity_type"):
            et = res["entity_type"]
            pii_cols[field] = (et, _mode_for(et, mode_overrides))

    # --- apply ---
    out: list[Any] = []
    for rec in records:
        if not isinstance(rec, dict):
            out.append(_redact_nested(rec, mode_overrides))
            continue
        nr: dict[str, Any] = {}
        for key, val in rec.items():
            if key.lower() in skip:
                nr[key] = val
            elif isinstance(val, str) and val.strip():
                if key in pii_cols:
                    et, mode = pii_cols[key]
                    nr[key] = mask(val, et, mode)
                elif key in freetext_cols:
                    nr[key] = redact_text(val, mode_overrides)
                else:
                    nr[key] = val  # column classified non-PII -> leave as-is
            elif isinstance(val, (dict, list)):
                nr[key] = _redact_nested(val, mode_overrides)
            else:
                nr[key] = val
        out.append(nr)
    return out


def _redact_nested(value: Any, mode_overrides: dict[str, MaskMode] | None) -> Any:
    """Defensively redact nested values that did not get a column-level verdict:
    every nested string is span-redacted; lists/dicts are recursed."""
    if isinstance(value, dict):
        return {k: _redact_nested(v, mode_overrides) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_nested(v, mode_overrides) for v in value]
    if isinstance(value, str) and value.strip():
        return redact_text(value, mode_overrides)
    return value
