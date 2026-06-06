from presidio_analyzer import AnalyzerEngine
from pii.recognizers.ca import (
    build_ca_sin_recognizer,
    build_ca_passport_recognizer,
    build_ca_ohip_recognizer,
    build_ca_ramq_recognizer,
    build_ca_drivers_license_recognizer,
    _luhn_valid,
)


def _engine_with(*recognizers):
    eng = AnalyzerEngine()
    for r in recognizers:
        eng.registry.add_recognizer(r)
    return eng


# CA_SIN
def test_ca_sin_accepts_luhn_valid():
    # 046-454-286 is a Luhn-valid SIN
    eng = _engine_with(build_ca_sin_recognizer())
    results = eng.analyze(text="My SIN is 046-454-286", entities=["CA_SIN"], language="en")
    assert any(r.entity_type == "CA_SIN" for r in results)


def test_ca_sin_rejects_random_9_digits():
    eng = _engine_with(build_ca_sin_recognizer())
    results = eng.analyze(text="Order number 123456789", entities=["CA_SIN"], language="en")
    assert not results


def test_luhn_valid_simple():
    assert _luhn_valid("046454286")
    assert not _luhn_valid("123456789")


# CA_PASSPORT — score below threshold without context, boosted with "passport"
def test_ca_passport_matches_with_context():
    eng = _engine_with(build_ca_passport_recognizer())
    results = eng.analyze(
        text="My passport number is AB123456",
        entities=["CA_PASSPORT"],
        language="en",
        score_threshold=0.4,
    )
    assert any(r.entity_type == "CA_PASSPORT" for r in results)


def test_ca_passport_below_threshold_without_context():
    eng = _engine_with(build_ca_passport_recognizer())
    results = eng.analyze(
        text="Reference code AB123456 is here",
        entities=["CA_PASSPORT"],
        language="en",
        score_threshold=0.4,
    )
    assert not results


# CA_OHIP
def test_ca_ohip_matches_with_separator():
    eng = _engine_with(build_ca_ohip_recognizer())
    results = eng.analyze(
        text="OHIP card 1234-567-890",
        entities=["CA_OHIP"],
        language="en",
    )
    assert any(r.entity_type == "CA_OHIP" for r in results)


# CA_RAMQ
def test_ca_ramq_matches():
    eng = _engine_with(build_ca_ramq_recognizer())
    results = eng.analyze(
        text="RAMQ ABCD 1234 5678",
        entities=["CA_RAMQ"],
        language="en",
    )
    assert any(r.entity_type == "CA_RAMQ" for r in results)


# CA_DRIVER_LICENSE
def test_ca_dl_ontario_matches():
    eng = _engine_with(build_ca_drivers_license_recognizer())
    results = eng.analyze(
        text="Driver licence A1234-56789-12345",
        entities=["CA_DRIVER_LICENSE"],
        language="en",
    )
    assert any(r.entity_type == "CA_DRIVER_LICENSE" for r in results)
