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
    "CA_BC_PHN": MaskMode.REDACT,
    "CA_RAMQ": MaskMode.REDACT,
    "MEDICAL_LICENSE": MaskMode.REDACT,
    # Joinable across tables without exposing the value
    "IP_ADDRESS": MaskMode.HASH,
    "CRYPTO": MaskMode.HASH,
}


def default_mode_for(entity_type: str) -> MaskMode:
    """Return the default MaskMode for an entity type. Falls back to STAR."""
    return DEFAULT_MODE_BY_ENTITY.get(entity_type, MaskMode.STAR)
