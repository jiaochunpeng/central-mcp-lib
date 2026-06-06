"""Centralized PII detection, file scanning, classification, and masking."""
from .detector import scan_pii, contains_pii
from .file_scanner import scan_file
from .classifier import classify_column
from .masker import mask, mask_record
from .record_masker import redact_text, redact_records
from .modes import MaskMode, DEFAULT_MODE_BY_ENTITY, default_mode_for
from .exceptions import PiiEngineError, PiiOptionalDepMissing, PiiMaskingError

__all__ = [
    "scan_pii", "contains_pii",
    "scan_file",
    "classify_column",
    "mask", "mask_record",
    "redact_text", "redact_records",
    "MaskMode", "DEFAULT_MODE_BY_ENTITY", "default_mode_for",
    "PiiEngineError", "PiiOptionalDepMissing", "PiiMaskingError",
]
