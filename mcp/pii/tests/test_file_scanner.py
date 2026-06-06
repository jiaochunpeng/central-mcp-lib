from pathlib import Path

import pytest

from pii.file_scanner import scan_file

FIXTURES = Path(__file__).parent / "fixtures"


def test_scan_text_file_finds_email():
    findings = scan_file(FIXTURES / "sample.txt")
    assert any(f["entity_type"] == "EMAIL_ADDRESS" for f in findings)


def test_scan_csv_finds_email_column():
    findings = scan_file(FIXTURES / "sample.csv")
    assert any(f["entity_type"] == "EMAIL_ADDRESS" for f in findings)


def test_scan_json_finds_email():
    findings = scan_file(FIXTURES / "sample.json")
    assert any(f["entity_type"] == "EMAIL_ADDRESS" for f in findings)


def test_scan_nonexistent_returns_empty():
    assert scan_file(FIXTURES / "does_not_exist.txt") == []


def test_scan_binary_extension_returns_empty():
    # We don't actually have an .exe; the dispatcher should short-circuit
    # before reading. Use a path with a known binary extension.
    p = FIXTURES / "fake.exe"
    p.write_bytes(b"\x00\x01\x02")
    try:
        assert scan_file(p) == []
    finally:
        p.unlink()


def test_finding_shape():
    findings = scan_file(FIXTURES / "sample.txt")
    f = findings[0]
    assert set(f.keys()) == {"entity_type", "start", "end", "score", "snippet"}
