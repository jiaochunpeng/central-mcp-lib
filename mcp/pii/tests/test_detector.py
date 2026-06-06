import pytest
from pii.detector import scan_pii, contains_pii


def test_scan_email_finds_email_address():
    findings = scan_pii("Email me at john@example.com")
    assert any(f["entity_type"] == "EMAIL_ADDRESS" for f in findings)


def test_scan_credit_card():
    findings = scan_pii("Card: 4111-1111-1111-1111")
    assert any(f["entity_type"] == "CREDIT_CARD" for f in findings)


def test_scan_ca_sin_luhn_valid():
    findings = scan_pii("My SIN is 046-454-286")
    assert any(f["entity_type"] == "CA_SIN" for f in findings)


def test_scan_street_address():
    findings = scan_pii("Mail to 147 Macara Cres")
    assert any(f["entity_type"] == "STREET_ADDRESS" for f in findings)


def test_scan_empty_text():
    assert scan_pii("") == []


def test_scan_whitespace_only():
    assert scan_pii("   \n\t") == []


def test_finding_shape():
    findings = scan_pii("john@example.com")
    f = findings[0]
    assert set(f.keys()) == {"entity_type", "start", "end", "score", "snippet"}
    assert isinstance(f["start"], int)
    assert isinstance(f["end"], int)
    assert 0.0 <= f["score"] <= 1.0
    # snippet is masked, never the raw matched value (it crosses into model context)
    assert f["snippet"] == "j***@example.com"


def test_snippet_is_masked_not_raw_email():
    findings = scan_pii("Email me at john@example.com")
    f = next(f for f in findings if f["entity_type"] == "EMAIL_ADDRESS")
    assert "john@example.com" not in f["snippet"]
    assert f["snippet"] == "j***@example.com"


def test_snippet_redacts_high_sensitivity_entities():
    # CREDIT_CARD default mode is REDACT -> empty snippet, no digits may leak
    findings = scan_pii("Card: 4111-1111-1111-1111")
    f = next(f for f in findings if f["entity_type"] == "CREDIT_CARD")
    assert f["snippet"] == ""
    assert "4111" not in f["snippet"]


def test_contains_pii_true():
    assert contains_pii("Contact: john@example.com") is True


def test_contains_pii_false():
    assert contains_pii("The weather is nice today") is False


def test_score_threshold_param():
    # With an impossible threshold (>1.0), no finding can pass — Presidio uses >= filter
    assert scan_pii("john@example.com", score_threshold=1.01) == []
