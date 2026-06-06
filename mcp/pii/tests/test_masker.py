import pytest
from pii.masker import mask, mask_record
from pii.modes import MaskMode


# STAR
def test_star_email():
    out = mask("alice@example.com", "EMAIL_ADDRESS", MaskMode.STAR)
    assert out.startswith("a") and "@example.com" in out and "***" in out


def test_star_short_value():
    out = mask("Bo", "PERSON", MaskMode.STAR)
    # Short values get padded with stars
    assert "*" in out


def test_star_digits():
    out = mask("4155551234", "PHONE_NUMBER", MaskMode.STAR)
    assert out.startswith("415") and "*" in out


# FAKE — deterministic
def test_fake_email_is_email():
    out = mask("alice@example.com", "EMAIL_ADDRESS", MaskMode.FAKE)
    assert "@" in out


def test_fake_is_deterministic():
    a = mask("alice@example.com", "EMAIL_ADDRESS", MaskMode.FAKE)
    b = mask("alice@example.com", "EMAIL_ADDRESS", MaskMode.FAKE)
    assert a == b


def test_fake_phone_is_phone_like():
    out = mask("4155551234", "PHONE_NUMBER", MaskMode.FAKE)
    digits = sum(1 for c in out if c.isdigit())
    assert digits >= 7


# HASH
def test_hash_is_stable():
    a = mask("192.168.1.1", "IP_ADDRESS", MaskMode.HASH)
    b = mask("192.168.1.1", "IP_ADDRESS", MaskMode.HASH)
    assert a == b


def test_hash_is_16_hex():
    out = mask("test", "IP_ADDRESS", MaskMode.HASH)
    assert len(out) == 16
    int(out, 16)  # parseable as hex


def test_hash_differs_per_input():
    assert mask("a", "IP_ADDRESS", MaskMode.HASH) != mask("b", "IP_ADDRESS", MaskMode.HASH)


# REDACT
def test_redact_is_empty():
    assert mask("anything", "US_SSN", MaskMode.REDACT) == ""


# Default mode lookup
def test_default_mode_for_known_entity():
    # EMAIL_ADDRESS defaults to STAR
    out = mask("john@example.com", "EMAIL_ADDRESS")
    assert "***" in out  # STAR output


def test_default_mode_for_unknown_entity_is_star():
    # Unknown entity_type falls through to STAR
    out = mask("hello", "DOES_NOT_EXIST")
    assert "*" in out


# Empty value
def test_mask_empty_value():
    assert mask("", "EMAIL_ADDRESS", MaskMode.STAR) == ""


# mask_record
def test_mask_record_applies_per_field():
    record = {"email": "a@b.com", "ssn": "046-454-286", "name": "Alice", "id": 1}
    result = mask_record(record, [("email", MaskMode.STAR), ("ssn", MaskMode.REDACT)])
    assert result["id"] == 1
    assert result["name"] == "Alice"  # not in fields list -> untouched
    assert result["email"] != "a@b.com"
    assert result["ssn"] == ""


def test_mask_record_skips_missing_fields():
    record = {"email": "a@b.com"}
    result = mask_record(record, [("email", MaskMode.STAR), ("nope", MaskMode.REDACT)])
    assert "email" in result and result["email"] != "a@b.com"
    assert "nope" not in result


def test_mask_record_skips_none_values():
    record = {"email": None}
    result = mask_record(record, [("email", MaskMode.STAR)])
    assert result["email"] is None
