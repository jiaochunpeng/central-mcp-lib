"""Manual smoke test — verifies the lib end-to-end without spawning the MCP server."""
from __future__ import annotations

import json
import sys

import pii


def main() -> int:
    sample = (
        "Please email John Smith at john.smith@example.com or call 415-555-0123. "
        "His SIN is 046-454-286 and he lives at 147 Macara Cres."
    )
    print("=== scan_pii ===")
    findings = pii.scan_pii(sample)
    print(json.dumps(findings, indent=2))

    print("\n=== classify_column ===")
    v = pii.classify_column("emailaddress1", ["a@b.com", "c@d.com", "e@f.com"])
    print(json.dumps(v, indent=2))

    print("\n=== mask (default modes) ===")
    for val, et in [
        ("john@example.com", "EMAIL_ADDRESS"),
        ("046-454-286", "CA_SIN"),
        ("4111-1111-1111-1111", "CREDIT_CARD"),
        ("192.168.1.1", "IP_ADDRESS"),
        ("John Smith", "PERSON"),
    ]:
        print(f"  {et}: {val!r} -> {pii.mask(val, et)!r}")

    print("\nAll smoke checks ran without raising.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
