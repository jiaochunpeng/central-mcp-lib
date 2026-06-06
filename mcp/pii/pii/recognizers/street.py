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
