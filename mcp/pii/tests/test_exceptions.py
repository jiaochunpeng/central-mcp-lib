from pii.exceptions import PiiEngineError, PiiOptionalDepMissing, PiiMaskingError


def test_engine_error_is_runtime_error():
    assert issubclass(PiiEngineError, RuntimeError)


def test_optional_dep_missing_is_engine_error():
    assert issubclass(PiiOptionalDepMissing, PiiEngineError)


def test_masking_error_is_runtime_error():
    assert issubclass(PiiMaskingError, RuntimeError)


def test_optional_dep_missing_carries_dep_name():
    err = PiiOptionalDepMissing("pdfminer.six")
    assert err.dep == "pdfminer.six"
    assert "pdfminer.six" in str(err)
