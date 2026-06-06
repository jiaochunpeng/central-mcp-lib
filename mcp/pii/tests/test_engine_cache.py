from pii.detector import _analyzer


def test_analyzer_is_cached():
    a = _analyzer()
    b = _analyzer()
    assert a is b


def test_analyzer_has_custom_entities():
    eng = _analyzer()
    supported = {
        ent
        for recognizer in eng.registry.recognizers
        for ent in recognizer.supported_entities
    }
    for required in ("STREET_ADDRESS", "CA_SIN", "CA_PASSPORT", "CA_OHIP", "CA_RAMQ", "CA_DRIVER_LICENSE"):
        assert required in supported
