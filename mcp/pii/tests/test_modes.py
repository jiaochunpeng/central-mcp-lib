from pii.modes import MaskMode, DEFAULT_MODE_BY_ENTITY, default_mode_for


def test_mask_mode_values():
    assert MaskMode.STAR.value == "star"
    assert MaskMode.FAKE.value == "fake"
    assert MaskMode.HASH.value == "hash"
    assert MaskMode.REDACT.value == "redact"


def test_email_defaults_to_star():
    assert default_mode_for("EMAIL_ADDRESS") == MaskMode.STAR


def test_ssn_defaults_to_redact():
    assert default_mode_for("US_SSN") == MaskMode.REDACT
    assert default_mode_for("CA_SIN") == MaskMode.REDACT


def test_credit_card_defaults_to_redact():
    assert default_mode_for("CREDIT_CARD") == MaskMode.REDACT


def test_ip_defaults_to_hash():
    assert default_mode_for("IP_ADDRESS") == MaskMode.HASH


def test_unknown_entity_defaults_to_star():
    assert default_mode_for("DOES_NOT_EXIST") == MaskMode.STAR


def test_default_mapping_is_complete():
    required = {
        "EMAIL_ADDRESS", "PHONE_NUMBER", "PERSON", "LOCATION", "STREET_ADDRESS",
        "US_SSN", "CA_SIN", "CREDIT_CARD", "US_BANK_NUMBER", "IBAN_CODE",
        "US_PASSPORT", "CA_PASSPORT", "US_DRIVER_LICENSE", "CA_DRIVER_LICENSE",
        "CA_OHIP", "CA_RAMQ", "MEDICAL_LICENSE",
        "IP_ADDRESS", "CRYPTO",
    }
    assert required.issubset(DEFAULT_MODE_BY_ENTITY.keys())
