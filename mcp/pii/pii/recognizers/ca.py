"""Canadian PII recognizers — SIN (Luhn-validated), BC PHN, passport, OHIP, RAMQ, driver's licence."""
from __future__ import annotations

from presidio_analyzer import Pattern, PatternRecognizer


# Hard boundaries for checksummed numeric IDs: the match may not touch any other
# letter or digit (so digit-runs inside hex hashes / base64 / longer numbers never
# match); punctuation, whitespace, quotes, and line edges are all acceptable.
_NO_ALNUM_BEFORE = r"(?<![0-9A-Za-z])"
_NO_ALNUM_AFTER = r"(?![0-9A-Za-z])"

# Canadian SIN: 9 digits, optionally separated by space or hyphen.
# Validated with Luhn checksum.
CA_SIN_REGEX = _NO_ALNUM_BEFORE + r"\d{3}[- ]?\d{3}[- ]?\d{3}" + _NO_ALNUM_AFTER

# BC Personal Health Number: 10 digits starting with 9, printed compact or 4-3-3
# ("9123 456 789"). Validated with the Ministry of Health mod-11 check digit.
CA_BC_PHN_REGEX = _NO_ALNUM_BEFORE + r"9\d{3}[- ]?\d{3}[- ]?\d{3}" + _NO_ALNUM_AFTER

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


# BC PHN check: digits 2-9 weighted, each product mod 11, summed; the check digit
# (position 10) is 11 minus (sum mod 11). Results of 10/11 are never issued.
_BC_PHN_WEIGHTS = (2, 4, 8, 5, 10, 9, 7, 3)


def _bc_phn_valid(digits: str) -> bool:
    if len(digits) != 10 or digits[0] != "9":
        return False
    remainder = sum(
        (int(d) * w) % 11 for d, w in zip(digits[1:9], _BC_PHN_WEIGHTS)
    ) % 11
    check = 11 - remainder
    return 1 <= check <= 9 and check == int(digits[9])


class _CASINRecognizer(PatternRecognizer):
    def validate_result(self, pattern_text: str) -> bool:
        digits = "".join(c for c in pattern_text if c.isdigit())
        return len(digits) == 9 and _luhn_valid(digits)


class _CABCPHNRecognizer(PatternRecognizer):
    def validate_result(self, pattern_text: str) -> bool:
        digits = "".join(c for c in pattern_text if c.isdigit())
        return _bc_phn_valid(digits)


def build_ca_sin_recognizer() -> PatternRecognizer:
    return _CASINRecognizer(
        supported_entity="CA_SIN",
        patterns=[Pattern(name="ca_sin", regex=CA_SIN_REGEX, score=0.85)],
    )


def build_ca_bc_phn_recognizer() -> PatternRecognizer:
    return _CABCPHNRecognizer(
        supported_entity="CA_BC_PHN",
        patterns=[Pattern(name="ca_bc_phn", regex=CA_BC_PHN_REGEX, score=0.85)],
        context=["phn", "health", "personal health number"],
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
