from presidio_analyzer import AnalyzerEngine
from pii.recognizers.street import build_street_recognizer


def _engine_with_street():
    engine = AnalyzerEngine()
    engine.registry.add_recognizer(build_street_recognizer())
    return engine


def test_street_address_matches_numbered_with_suffix():
    eng = _engine_with_street()
    results = eng.analyze(text="147 Macara Cres", entities=["STREET_ADDRESS"], language="en")
    assert any(r.entity_type == "STREET_ADDRESS" for r in results)


def test_street_address_matches_common_us_street():
    eng = _engine_with_street()
    results = eng.analyze(text="1600 Pennsylvania Ave", entities=["STREET_ADDRESS"], language="en")
    assert any(r.entity_type == "STREET_ADDRESS" for r in results)


def test_street_address_rejects_plain_city():
    eng = _engine_with_street()
    results = eng.analyze(text="Ottawa", entities=["STREET_ADDRESS"], language="en")
    assert not results


def test_street_address_rejects_plain_country():
    eng = _engine_with_street()
    results = eng.analyze(text="Canada", entities=["STREET_ADDRESS"], language="en")
    assert not results
