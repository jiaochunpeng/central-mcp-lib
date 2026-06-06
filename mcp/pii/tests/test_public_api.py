def test_top_level_imports():
    import pii
    assert hasattr(pii, "scan_pii")
    assert hasattr(pii, "contains_pii")
    assert hasattr(pii, "scan_file")
    assert hasattr(pii, "classify_column")
    assert hasattr(pii, "mask")
    assert hasattr(pii, "mask_record")
    assert hasattr(pii, "MaskMode")


def test_scan_pii_via_top_level():
    import pii
    findings = pii.scan_pii("Email: john@example.com")
    assert findings
    assert findings[0]["entity_type"] == "EMAIL_ADDRESS"
