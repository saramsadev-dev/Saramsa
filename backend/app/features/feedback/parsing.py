"""Turning an uploaded file into lines of feedback (TXT, PDF, DOCX, JSON string lists) or into
a table of rows (CSV, XLSX, JSON objects) whose text columns are found later.

Problems with the file itself raise ``FileUnreadable`` (422) with a message for the user.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import math
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import PurePath
from typing import Any

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from openpyxl import load_workbook
from pypdf import PdfReader
from pypdf.errors import FileNotDecryptedError, PdfReadError

from app.core.errors import AppError, ValidationFailed

logger = logging.getLogger(__name__)

#: Extension → format. ``.xls`` is refused separately with a hint to convert it.
EXTENSIONS = {
    ".csv": "csv",
    ".xlsx": "xlsx",
    ".json": "json",
    ".txt": "txt",
    ".pdf": "pdf",
    ".docx": "docx",
}

# DOCX and XLSX are zip archives; refuse ones that inflate past this many bytes (zip bombs).
# The central directory can lie about sizes, so the bytes actually inflated are counted.
MAX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
_INFLATE_CHUNK_BYTES = 64 * 1024
_BOM = "﻿"

csv.field_size_limit(2**31 - 1)


class FileUnreadable(ValidationFailed):
    """The file's content can't be turned into feedback (corrupt, encrypted, empty...)."""


class UnsupportedFileType(AppError):
    status_code, code, default_message = 415, "unsupported_file_type", "Unsupported file type"


class FileTooLarge(AppError):
    status_code, code, default_message = 413, "file_too_large", "The file is too large"


@dataclass
class ParsedFile:
    """Either ``lines`` (one feedback item each) or ``headers`` + ``rows`` (a table)."""

    lines: list[str] | None = None
    headers: list[str] = field(default_factory=list)
    rows: list[dict[str, Any]] = field(default_factory=list)

    @property
    def is_table(self) -> bool:
        return self.lines is None


def detect_format(filename: str) -> str:
    ext = PurePath(filename or "").suffix.lower()
    if ext == ".xls":
        raise UnsupportedFileType("Old Excel files (.xls) are not supported; save the file as .xlsx or .csv")
    if ext not in EXTENSIONS:
        raise UnsupportedFileType("Upload a .csv, .xlsx, .json, .txt, .pdf or .docx file")
    return EXTENSIONS[ext]


def parse(fmt: str, content: bytes) -> ParsedFile:
    if fmt == "csv":
        # Excel workbooks saved with a .csv name are common; a zip header gives them away.
        return _parse_xlsx(content) if content[:2] == b"PK" else _parse_csv(content)
    if fmt == "xlsx":
        return _parse_xlsx(content)
    if fmt == "json":
        return _parse_json(content)
    if fmt == "pdf":
        return ParsedFile(lines=_pdf_lines(content))
    if fmt == "docx":
        return ParsedFile(lines=_docx_lines(content))
    lines = split_lines(decode_text(content))
    if not lines:
        raise FileUnreadable("The text file has no feedback in it")
    return ParsedFile(lines=lines)


# --- Text -----------------------------------------------------------------------------------


def strip_nul(value: Any) -> Any:
    """``value`` without U+0000 in any string (dict keys too). Postgres text and JSONB can't store
    it, so one stray NUL made the whole import fail with a 500; it never carries meaning."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, list):
        return [strip_nul(v) for v in value]
    if isinstance(value, dict):
        return {strip_nul(k): strip_nul(v) for k, v in value.items()}
    return value


def decode_text(raw: bytes) -> str:
    """UTF-16 when it starts with its BOM (Excel's "Unicode text"), else UTF-8 (BOM-aware), then
    CP-1252 and Latin-1: Excel and Windows exports are often not UTF-8, and their smart quotes,
    dashes and non-breaking spaces should survive. NULs are dropped (see ``strip_nul``)."""
    encodings = ("utf-16", "utf-8-sig", "cp1252", "latin-1") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else (
        "utf-8-sig", "cp1252", "latin-1")
    for encoding in encodings:
        try:
            return strip_nul(raw.decode(encoding))
        except UnicodeDecodeError:
            continue
    return strip_nul(raw.decode("utf-8", errors="replace"))  # pragma: no cover - latin-1 decodes any bytes


def split_lines(text: str) -> list[str]:
    """Non-empty, trimmed lines, whatever the line endings."""
    if text.startswith(_BOM):
        text = text[len(_BOM):]
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return [line.strip() for line in normalized.split("\n") if line.strip()]


# --- PDF ------------------------------------------------------------------------------------


def _pdf_lines(content: bytes) -> list[str]:
    try:
        reader = PdfReader(io.BytesIO(content))
    except (PdfReadError, ValueError, OSError) as exc:
        raise FileUnreadable(f"The PDF could not be read: {exc}") from exc
    if reader.is_encrypted:
        raise FileUnreadable("The PDF is encrypted; remove the password and upload it again")
    lines: list[str] = []
    try:
        for page in reader.pages:
            lines += split_lines(page.extract_text() or "")
    except FileNotDecryptedError as exc:
        raise FileUnreadable("The PDF is encrypted; remove the password and upload it again") from exc
    except PdfReadError as exc:
        raise FileUnreadable(f"The PDF could not be read: {exc}") from exc
    if not lines:
        raise FileUnreadable(
            "The PDF has no extractable text; scanned (image-only) PDFs are not supported"
        )
    return lines


# --- Zip-based formats ------------------------------------------------------------------------


def _check_inflated_size(content: bytes, label: str) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            total = 0
            for info in archive.infolist():
                with archive.open(info) as member:
                    while chunk := member.read(_INFLATE_CHUNK_BYTES):
                        total += len(chunk)
                        if total > MAX_UNCOMPRESSED_BYTES:
                            raise FileUnreadable(f"The {label} file is too large to process; split it into smaller files")
    except (zipfile.BadZipFile, zipfile.LargeZipFile, NotImplementedError, RuntimeError) as exc:
        raise FileUnreadable(f"The {label} file could not be read; it may be corrupted or password-protected") from exc


def _docx_lines(content: bytes) -> list[str]:
    """Each paragraph, soft line break and table cell (nested tables too) gives lines."""
    _check_inflated_size(content, "Word")
    try:
        document = Document(io.BytesIO(content))
    except (PackageNotFoundError, zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise FileUnreadable("The Word file could not be read; it may be corrupted or password-protected") from exc

    lines: list[str] = []

    def walk(tables) -> None:
        for table in tables:
            for row in table.rows:
                for cell in row.cells:
                    for paragraph in cell.paragraphs:
                        lines.extend(split_lines(paragraph.text))
                    walk(cell.tables)

    for paragraph in document.paragraphs:
        lines.extend(split_lines(paragraph.text))
    walk(document.tables)
    if not lines:
        raise FileUnreadable("The Word file has no text in it")
    return lines


def _parse_xlsx(content: bytes) -> ParsedFile:
    _check_inflated_size(content, "Excel")
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises many types for damaged workbooks
        raise FileUnreadable("The Excel file could not be read; it may be corrupted or password-protected") from exc
    try:
        sheet = workbook.worksheets[0]
        raw_rows = [list(r) for r in sheet.iter_rows(values_only=True)]
    finally:
        workbook.close()
    raw_rows = [r for r in raw_rows if any(not _blank(v) for v in r)]
    if not raw_rows:
        raise FileUnreadable("The spreadsheet has no rows")
    headers = _unique_headers(raw_rows[0])
    rows = [
        {h: cell_value(v) for h, v in zip(headers, r) if not _blank(v)}
        for r in raw_rows[1:]
    ]
    return _table(headers, rows)


# --- CSV and JSON -------------------------------------------------------------------------------


def _parse_csv(content: bytes) -> ParsedFile:
    try:
        reader = csv.reader(io.StringIO(decode_text(content).lstrip(_BOM)))
        raw_rows = [r for r in reader if any(c.strip() for c in r)]
    except csv.Error as exc:
        raise FileUnreadable(f"The CSV file could not be read: {exc}") from exc
    if not raw_rows:
        raise FileUnreadable("The CSV file has no rows")
    headers = _unique_headers(raw_rows[0])
    rows = [{h: v.strip() for h, v in zip(headers, r) if v.strip()} for r in raw_rows[1:]]
    return _table(headers, rows)


def _parse_json(content: bytes) -> ParsedFile:
    try:
        data = strip_nul(json.loads(decode_text(content)))  # "\u0000" escapes decode to NULs
    except ValueError as exc:
        raise FileUnreadable("The file is not valid JSON") from exc
    except RecursionError as exc:  # thousands of nested [ or {: the parser runs out of stack
        raise FileUnreadable("The JSON is nested too deeply to read") from exc
    if isinstance(data, dict):
        # {"comments": [...]}, {"reviews": [...]}...: the first non-empty list.
        data = next((v for v in data.values() if isinstance(v, list) and v), None)
    if not isinstance(data, list) or not data:
        raise FileUnreadable("The JSON must be a list of comments or objects, or an object holding such a list")
    if all(isinstance(v, str) for v in data):
        return ParsedFile(lines=[v.strip() for v in data if v.strip()])
    if not all(isinstance(v, dict) for v in data):
        raise FileUnreadable("The JSON list must hold only strings or only objects")
    headers: list[str] = []
    for obj in data:
        headers += [str(k) for k in obj if str(k) not in headers]
    rows = [{str(k): cell_value(v) for k, v in obj.items() if not _blank(v)} for obj in data]
    return _table(headers, rows)


def _table(headers: list[str], rows: list[dict[str, Any]]) -> ParsedFile:
    rows = [r for r in rows if r]
    if not rows:
        raise FileUnreadable("The file has a header but no rows")
    return ParsedFile(headers=headers, rows=rows)


def _unique_headers(raw: list[Any]) -> list[str]:
    headers: list[str] = []
    for i, value in enumerate(raw):
        name = "" if value is None else str(value).strip().lstrip(_BOM)
        name = name or f"Column {i + 1}"
        while name in headers:
            name = f"{name} ({i + 1})"
        headers.append(name)
    return headers


def _blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return isinstance(value, str) and not value.strip()


def cell_value(value: Any) -> Any:
    """A JSON-safe scalar: integral floats become ints (Excel stores 5 as 5.0), dates become
    ISO strings, nested JSON becomes its text."""
    if isinstance(value, bool) or isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else value
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)
