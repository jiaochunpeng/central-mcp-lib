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
