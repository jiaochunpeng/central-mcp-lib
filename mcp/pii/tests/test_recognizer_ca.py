from presidio_analyzer import AnalyzerEngine
from pii.recognizers.ca import (
    build_ca_sin_recognizer,
    build_ca_bc_phn_recognizer,
    build_ca_passport_recognizer,
    build_ca_ohip_recognizer,
    build_ca_ramq_recognizer,
    build_ca_drivers_license_recognizer,
    _luhn_valid,
    _bc_phn_valid,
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


def test_ca_sin_rejects_alnum_adjacent():
    # digits embedded in hex/longer tokens must not match; punctuation/quotes may touch
    eng = _engine_with(build_ca_sin_recognizer())
    for text in ("deadbeef046454286cafe", "x046454286", "046454286z", "1046454286"):
        assert not eng.analyze(text=text, entities=["CA_SIN"], language="en"), text
    for text in ('SIN: "046454286"', "sin=046-454-286,", "(046 454 286)"):
        results = eng.analyze(text=text, entities=["CA_SIN"], language="en")
        assert any(r.entity_type == "CA_SIN" for r in results), text


# CA_BC_PHN — 10 digits starting with 9, mod-11 check digit
def test_bc_phn_valid_simple():
    assert _bc_phn_valid("9123456798")
    assert not _bc_phn_valid("9123456792")   # wrong check digit
    assert not _bc_phn_valid("8123456798")   # must start with 9
    assert not _bc_phn_valid("912345679")    # 9 digits


def test_ca_bc_phn_accepts_valid_phn():
    eng = _engine_with(build_ca_bc_phn_recognizer())
    for text in ("PHN 9123456798", 'phn: "9123 456 798"', "health no 9123-456-798."):
        results = eng.analyze(text=text, entities=["CA_BC_PHN"], language="en")
        assert any(r.entity_type == "CA_BC_PHN" for r in results), text


def test_ca_bc_phn_rejects_bad_check_digit():
    eng = _engine_with(build_ca_bc_phn_recognizer())
    assert not eng.analyze(text="PHN 9123456792", entities=["CA_BC_PHN"], language="en")


def test_ca_bc_phn_rejects_alnum_adjacent():
    eng = _engine_with(build_ca_bc_phn_recognizer())
    for text in ("sha256:9123456798ab", "deadbeef9123456798", "x9123456798", "91234567980"):
        assert not eng.analyze(text=text, entities=["CA_BC_PHN"], language="en"), text


def test_medical_license_disabled_in_scan_pii():
    # BB1388568 is the canonical DEA-format example; the US MEDICAL_LICENSE
    # recognizer is disabled by default (hex-hash false positives, wrong country)
    from pii import scan_pii
    findings = scan_pii("practitioner licence BB1388568")
    assert not any(f["entity_type"] == "MEDICAL_LICENSE" for f in findings)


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
