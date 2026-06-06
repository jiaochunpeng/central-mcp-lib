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
