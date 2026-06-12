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
from .masker import mask
from .recognizers import register_custom_recognizers


DEFAULT_SCORE_THRESHOLD = float(os.environ.get("PII_SCORE_THRESHOLD", "0.4"))

# Entity types excluded from all detection paths (scan_pii, contains_pii, and the
# scanners/maskers built on them). Override via PII_DISABLED_ENTITIES — a
# comma-separated list of Presidio entity names; set it to an empty string to
# re-enable everything.
# MEDICAL_LICENSE is Presidio's US DEA practitioner-licence matcher (2 letters +
# 7 digits + checksum) — irrelevant to Canadian data and a constant false positive
# inside hex hashes (lockfiles, digests). Canadian health numbers are covered by
# CA_BC_PHN / CA_OHIP / CA_RAMQ instead.
DISABLED_ENTITIES: frozenset[str] = frozenset(
    e.strip().upper()
    for e in os.environ.get(
        "PII_DISABLED_ENTITIES", "IP_ADDRESS,URL,MEDICAL_LICENSE"
    ).split(",")
    if e.strip()
)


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

    `snippet` is the **masked** form of the matched substring (per the per-entity
    policy in modes.py: STAR partial-reveal for name/email, REDACT for SSN/card,
    etc.), never the raw value. These findings cross the MCP tool boundary
    (scan_pii / scan_file) into the model context, so the raw substring must never
    appear here. Internal callers that need the original text (redact_text) use the
    start/end offsets against their own copy of the string, not this field.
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
            # Masked, never raw — see the docstring. The finding leaves the tool
            # boundary into the model context, so it must carry only the masked form.
            "snippet": mask(text[r.start:r.end], r.entity_type),
        }
        for r in results
        if r.entity_type not in DISABLED_ENTITIES
    ]


def contains_pii(text: str, score_threshold: float = DEFAULT_SCORE_THRESHOLD) -> bool:
    """Boolean fast-path: True if any PII finding exceeds the threshold."""
    return len(scan_pii(text, score_threshold=score_threshold)) > 0
