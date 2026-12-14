"""Bounded, read-only extraction inside a disposable media worker."""

from __future__ import annotations

import csv
import io
import json
import re
from itertools import islice
from zipfile import ZipFile

MAX_BYTES = 2_000_000
MAX_ROWS = 5000


def _sheet(data):
    from openpyxl import load_workbook

    with ZipFile(io.BytesIO(data)) as z:
        if len(z.infolist()) > 500 or sum(f.file_size for f in z.infolist()) > 12_000_000:
            raise ValueError("Workbook too large")
    book = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
    try:
        for sheet in book.worksheets:
            if sheet.sheet_state == "visible":
                yield [sheet.title]
                yield from sheet.iter_rows(values_only=True, max_col=64)
    finally:
        book.close()


def _lines(fmt, data):
    if fmt == "pdf":
        from pypdf import PdfReader

        if not data.startswith(b"%PDF-"):
            raise ValueError("Invalid PDF")
        doc = PdfReader(io.BytesIO(data), strict=True)
        if doc.is_encrypted or len(doc.pages) > 30:
            raise ValueError("Unsupported PDF")
        for i, page in enumerate(doc.pages, 1):
            for line in page.extract_text(extraction_mode="layout").splitlines():
                if line.strip():
                    yield f"p{i} {line}"
        return
    if fmt == "xlsx":
        rows = _sheet(data)
    else:
        text = data.decode("utf-8-sig")
        if "\0" in text:
            raise ValueError("Binary input")
        if fmt == "json":
            obj = json.loads(text)
            if isinstance(obj, dict):
                for k, v in obj.items():
                    for item in v if isinstance(v, list) else [v]:
                        yield f"{k} {json.dumps(item, ensure_ascii=False)}"
            else:
                for row in obj if isinstance(obj, list) else [obj]:
                    yield json.dumps(row, ensure_ascii=False)
            return
        if fmt == "txt":
            yield from text.splitlines()
            return
        if fmt not in ("csv", "tsv"):
            raise ValueError("Unsupported format")
        rows = csv.reader(io.StringIO(text), delimiter="\t" if fmt == "tsv" else ",", strict=True)
    for row in rows:
        yield " | ".join("" if cell is None else str(cell) for cell in row[:64]).rstrip(" |")


def read_game_data(fmt, data, question):
    """Expose only relevant rows, with locations for evidence and a bounded prompt."""
    if not 0 < len(data) <= MAX_BYTES:
        raise ValueError("File size")
    terms = set(re.findall(r"\w{3,}", question.casefold()))
    lines = []
    for i, raw in enumerate(islice(_lines(fmt, data), MAX_ROWS), 1):
        line = " ".join(raw.split())
        if line:
            hits = len(terms.intersection(re.findall(r"\w{3,}", line.casefold())))
            lines.append((i, hits, line[:600]))
    if not lines:
        raise ValueError("No readable rows")
    ranked = sorted(lines, key=lambda t: (t[0] > 4, -t[1]))
    selected = []
    size = 0
    for i, _, line in ranked:
        if size + len(line) > 6000 or len(selected) >= 80:
            break
        selected.append((i, line))
        size += len(line)
    return dict(source="Uploaded " + fmt.upper(), excerpt=True, rows=sorted(selected))
