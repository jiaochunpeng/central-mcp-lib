"""File PII scanner — dispatches a file path to the right backend by extension.

Supported types:
  CSV / TSV / Excel / JSON  -> presidio-structured (column-aware)
  PDF                       -> pdfminer.six -> scan_pii
  PNG / JPG / TIFF / BMP    -> presidio-image-redactor (OCR + analyzer)
  Anything else             -> read as UTF-8 text -> scan_pii

Optional backends degrade gracefully (missing dep -> [] + stderr warning).

Finding shape matches detector.scan_pii.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from .detector import scan_pii, DISABLED_ENTITIES
from .masker import mask


MAX_BYTES = int(os.environ.get("PII_FILE_MAX_BYTES", str(2 * 1024 * 1024)))
MAX_TABULAR_ROWS = int(os.environ.get("PII_FILE_MAX_ROWS", "10000"))

CSV_EXTS = {".csv", ".tsv"}
EXCEL_EXTS = {".xlsx", ".xls", ".xlsm"}
JSON_EXTS = {".json", ".jsonl", ".ndjson"}
PDF_EXTS = {".pdf"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif"}

BINARY_SKIP = {
    ".exe", ".dll", ".so", ".dylib", ".bin",
    ".zip", ".tar", ".gz", ".7z", ".rar",
    ".woff", ".woff2", ".ttf", ".otf",
    ".mp3", ".mp4", ".mov", ".avi", ".webm", ".wav", ".flac",
    ".pyc", ".class", ".o", ".a",
}


def scan_file(path: str | Path) -> list[dict[str, Any]]:
    """Return PII findings for the file at `path`. Empty list on any failure."""
    p = Path(path)
    try:
        if not p.exists() or not p.is_file():
            return []
    except OSError:
        return []

    ext = p.suffix.lower()
    if ext in BINARY_SKIP:
        return []

    try:
        if ext in CSV_EXTS:
            return _scan_csv(p)
        if ext in EXCEL_EXTS:
            return _scan_excel(p)
        if ext in JSON_EXTS:
            return _scan_json(p)
        if ext in PDF_EXTS:
            return _scan_pdf(p)
        if ext in IMAGE_EXTS:
            return _scan_image(p)
        return _scan_text_file(p)
    except Exception as e:
        print(f"file_pii_scanner: {p.name}: {e}", file=sys.stderr)
        return []


def _scan_text_file(p: Path) -> list[dict[str, Any]]:
    with p.open("r", encoding="utf-8", errors="replace") as f:
        text = f.read(MAX_BYTES)
    return scan_pii(text)


def _scan_csv(p: Path) -> list[dict[str, Any]]:
    try:
        import pandas as pd
        from presidio_structured import PandasAnalysisBuilder
    except ImportError:
        return _scan_text_file(p)

    sep = "\t" if p.suffix.lower() == ".tsv" else ","
    df = pd.read_csv(p, sep=sep, nrows=MAX_TABULAR_ROWS, dtype=str, keep_default_na=False)
    return _structured_findings(PandasAnalysisBuilder().generate_analysis(df), source=p.name)


def _scan_excel(p: Path) -> list[dict[str, Any]]:
    try:
        import pandas as pd
        from presidio_structured import PandasAnalysisBuilder
    except ImportError:
        return []

    findings: list[dict[str, Any]] = []
    xls = pd.ExcelFile(p)
    for sheet in xls.sheet_names:
        df = pd.read_excel(xls, sheet_name=sheet, nrows=MAX_TABULAR_ROWS, dtype=str)
        df = df.fillna("")
        findings.extend(_structured_findings(
            PandasAnalysisBuilder().generate_analysis(df),
            source=f"{p.name}#{sheet}",
        ))
    return findings


def _scan_json(p: Path) -> list[dict[str, Any]]:
    try:
        from presidio_structured import JsonAnalysisBuilder
    except ImportError:
        return _scan_text_file(p)

    raw = p.read_text(encoding="utf-8", errors="replace")[:MAX_BYTES]
    if p.suffix.lower() in {".jsonl", ".ndjson"}:
        seen: dict[str, str] = {}
        for line in raw.splitlines()[:MAX_TABULAR_ROWS]:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            analysis = JsonAnalysisBuilder().generate_analysis(obj)
            for k, v in analysis.entity_mapping.items():
                if v:
                    seen.setdefault(k, v)
        return [_finding_for_key(k, v, source=p.name) for k, v in seen.items()]

    data = json.loads(raw)
    analysis = JsonAnalysisBuilder().generate_analysis(data)
    return [
        _finding_for_key(k, v, source=p.name)
        for k, v in analysis.entity_mapping.items()
        if v
    ]


def _scan_pdf(p: Path) -> list[dict[str, Any]]:
    try:
        from pdfminer.high_level import extract_text
    except ImportError:
        return []
    text = extract_text(str(p)) or ""
    if not text.strip():
        return []
    return scan_pii(text[:MAX_BYTES])


def _scan_image(p: Path) -> list[dict[str, Any]]:
    try:
        from PIL import Image
        from presidio_image_redactor import ImageAnalyzerEngine
    except ImportError:
        return []

    engine = ImageAnalyzerEngine()
    with Image.open(p) as img:
        results = engine.analyze(image=img)
    return [
        {
            "entity_type": r.entity_type,
            "start": int(getattr(r, "start", 0) or 0),
            "end": int(getattr(r, "end", 0) or 0),
            "score": round(float(getattr(r, "score", 1.0)), 3),
            # OCR text is raw PII lifted off the image — mask it (per modes.py policy)
            # before it crosses the tool boundary. Fall back to a placeholder when the
            # backend gives no text.
            "snippet": (
                mask(ocr_text, r.entity_type)
                if (ocr_text := getattr(r, "text", None))
                else f"<image:{p.name}>"
            ),
        }
        for r in results
        if r.entity_type not in DISABLED_ENTITIES
    ]


def _structured_findings(analysis: Any, source: str) -> list[dict[str, Any]]:
    mapping = getattr(analysis, "entity_mapping", {}) or {}
    return [
        _finding_for_key(key, entity, source=source)
        for key, entity in mapping.items()
        if entity
    ]


def _finding_for_key(key: str, entity: str, source: str) -> dict[str, Any]:
    return {
        "entity_type": entity,
        "start": 0,
        "end": 0,
        "score": 1.0,
        "snippet": f"{source} :: {key}",
    }
