from presidio_analyzer import AnalyzerEngine
from pii.recognizers import register_custom_recognizers


def test_register_adds_all_custom_entities():
    eng = AnalyzerEngine()
    register_custom_recognizers(eng)

    supported = {r for recognizer in eng.registry.recognizers for r in recognizer.supported_entities}
    assert {"STREET_ADDRESS", "CA_SIN", "CA_PASSPORT", "CA_OHIP", "CA_RAMQ", "CA_DRIVER_LICENSE"}.issubset(supported)


def test_register_is_idempotent():
    eng = AnalyzerEngine()
    register_custom_recognizers(eng)
    n1 = len(eng.registry.recognizers)
    register_custom_recognizers(eng)
    n2 = len(eng.registry.recognizers)
    # Idempotent: registering twice should not duplicate
    assert n1 == n2
