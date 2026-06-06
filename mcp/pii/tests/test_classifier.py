from pii.classifier import classify_column


def test_email_column_with_email_samples_is_pii():
    v = classify_column("email", ["alice@example.com", "bob@example.com", "carol@example.com"])
    assert v["is_pii"] is True
    assert v["entity_type"] == "EMAIL_ADDRESS"
    assert v["confidence"] >= 0.5


def test_email_column_with_non_email_samples_is_not_pii():
    # Column name suggests email but samples don't — false-positive guard
    v = classify_column("email", ["red", "green", "blue"])
    assert v["is_pii"] is False


def test_non_email_column_with_email_samples_is_pii():
    # Column name doesn't match but samples are clear PII — catches misnamed columns
    v = classify_column("field1", ["alice@example.com", "bob@example.com", "carol@example.com"])
    assert v["is_pii"] is True
    assert v["entity_type"] == "EMAIL_ADDRESS"


def test_phone_column_with_phone_samples():
    v = classify_column("telephone1", ["415-555-0123", "212-555-9876", "415-555-2222"])
    assert v["is_pii"] is True


def test_neither_signal_present():
    v = classify_column("product_code", ["A001", "B042", "X999"])
    assert v["is_pii"] is False
    assert v["entity_type"] is None


def test_firstname_column_with_name_samples():
    # PERSON is recognized by Presidio with enough context — but names alone are tricky.
    # We rely primarily on the column-name heuristic here.
    v = classify_column("firstname", ["John", "Jane", "Bob"])
    assert v["is_pii"] is True
    assert v["entity_type"] == "PERSON"


def test_empty_samples_uses_name_only():
    v = classify_column("emailaddress1", [])
    # With empty samples, we lean on the column name — but require some sample evidence
    # for confirmation. Empty samples mean we can't confirm.
    assert v["is_pii"] is False
    assert "no samples" in " ".join(v["reasons"]).lower()


def test_verdict_shape():
    v = classify_column("email", ["a@b.com"])
    assert set(v.keys()) == {"is_pii", "entity_type", "confidence", "reasons"}
