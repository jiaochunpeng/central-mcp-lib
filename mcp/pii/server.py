"""MCP server exposing the pii package as tools."""
from __future__ import annotations

from mcp.server.fastmcp import FastMCP

import pii as _pii
from pii.modes import MaskMode


mcp = FastMCP("pii")


@mcp.tool()
def scan_pii(text: str) -> list[dict]:
    """Return PII findings in `text`. Each finding has entity_type, start, end, score, snippet.

    `snippet` is masked (per the modes.py per-entity policy), never the raw matched value.
    """
    return _pii.scan_pii(text)


@mcp.tool()
def contains_pii(text: str) -> bool:
    """Return True if `text` contains any PII above the default score threshold."""
    return _pii.contains_pii(text)


@mcp.tool()
def scan_file(path: str) -> list[dict]:
    """Return PII findings for the file at `path`. Dispatches by extension (CSV/Excel/JSON/PDF/image/text).

    Findings carry a masked `snippet`, never raw file content.
    """
    return _pii.scan_file(path)


@mcp.tool()
def classify_column(name: str, samples: list[str]) -> dict:
    """Classify whether a database / CRM column is PII based on its name and sample values.

    Returns: {is_pii, entity_type, confidence, reasons}.
    """
    return _pii.classify_column(name, samples)


@mcp.tool()
def mask(value: str, entity_type: str, mode: str = "") -> str:
    """Mask a single value. `mode` is one of: star, fake, hash, redact (empty = entity-type default)."""
    m = MaskMode(mode) if mode else None
    return _pii.mask(value, entity_type, m)


if __name__ == "__main__":
    mcp.run()
