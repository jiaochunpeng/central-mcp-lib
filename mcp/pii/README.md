# pii — central PII library

Detection, file scanning, column classification, and masking. Wraps Microsoft Presidio with custom Canadian recognizers.

See `SERVER.md` for the MCP-tool surface.

## Development

```bash
uv sync --extra dev --extra pdf --extra image
uv run pytest                       # unit tests
uv run pytest -m integration        # MCP e2e tests
uv run python scripts/smoke.py      # manual smoke test
```

The spaCy model (`en_core_web_lg`) is a declared dependency and installs automatically via `uv sync`.

## Design

Spec: `~/.agents/mcp/docs/specs/2026-05-28-centralized-pii-detection-design.md`
Plan: `~/.agents/mcp/docs/plans/2026-05-28-centralized-pii-detection.md`
