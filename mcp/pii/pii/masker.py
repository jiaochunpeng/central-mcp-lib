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
