"""Custom Presidio recognizers — Canadian + street address."""
from __future__ import annotations

from presidio_analyzer import AnalyzerEngine

from .street import build_street_recognizer
from .ca import (
    build_ca_sin_recognizer,
    build_ca_bc_phn_recognizer,
    build_ca_passport_recognizer,
    build_ca_ohip_recognizer,
    build_ca_ramq_recognizer,
    build_ca_drivers_license_recognizer,
)


_CUSTOM_ENTITIES = {
    "STREET_ADDRESS", "CA_SIN", "CA_BC_PHN", "CA_PASSPORT",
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
    engine.registry.add_recognizer(build_ca_bc_phn_recognizer())
    engine.registry.add_recognizer(build_ca_passport_recognizer())
    engine.registry.add_recognizer(build_ca_ohip_recognizer())
    engine.registry.add_recognizer(build_ca_ramq_recognizer())
    engine.registry.add_recognizer(build_ca_drivers_license_recognizer())


__all__ = ["register_custom_recognizers"]
