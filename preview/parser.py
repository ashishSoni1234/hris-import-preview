"""
parser.py — Pure Python, no Django imports.

Reads an uploaded file-like object, decodes it as UTF-8 (with or without BOM),
parses it with csv.DictReader, and normalises every row according to the
Normalisation Rules.

Returns:
    list[dict]  — each dict has all CSV fields (normalised) plus a synthetic
                  '_row_num' key (int, 1-indexed, counting only data rows;
                  the header itself is row 0 and is NOT counted).

Raises:
    ParseError  — if the file cannot be decoded, is missing required headers,
                  or is otherwise malformed. Never lets a raw exception bubble.

Normalisation Rules applied here:
  - Trim leading/trailing whitespace from every field value.
  - Lowercase 'email' and 'manager_email'.
  - Do NOT alter 'employee_id' or 'manager_id' (case-sensitive).

Assumption: Row 1 = the first data row after the header line.  The header
itself is not assigned a row number.  This is stated explicitly in the README.
"""

import csv
import io
from collections import Counter
from typing import IO, List

REQUIRED_HEADERS = {
    'employee_id',
    'employee_name',
    'email',
    'manager_id',
    'manager_email',
    'department',
}

# Fields that must be lowercased after trimming.
LOWERCASE_FIELDS = {'email', 'manager_email'}

# Fields that must NOT be altered (case-sensitive IDs).
PRESERVE_CASE_FIELDS = {'employee_id', 'manager_id'}


class ParseError(Exception):
    """Raised when the uploaded file cannot be parsed."""


def parse_upload(file_obj: IO[bytes]) -> List[dict]:
    """
    Parse a file-like object (binary mode) into a list of normalised row dicts.

    Each returned dict contains all CSV columns plus '_row_num' (1-indexed
    data-row position, excluding the header).

    Args:
        file_obj: A binary-mode file-like object (e.g. Django InMemoryUploadedFile).

    Returns:
        List of normalised row dicts with '_row_num' keys attached.

    Raises:
        ParseError: On decode failure, missing required headers, or CSV read errors.
    """
    # --- 1. Read and decode -------------------------------------------------
    try:
        raw_bytes = file_obj.read()
    except Exception as exc:
        raise ParseError(f"Could not read uploaded file: {exc}") from exc

    try:
        # utf-8-sig strips the UTF-8 BOM if present; falls back cleanly to
        # plain UTF-8.
        text = raw_bytes.decode('utf-8-sig')
    except UnicodeDecodeError as exc:
        raise ParseError(
            f"File is not valid UTF-8: {exc}.  "
            "Please save your CSV as UTF-8 and re-upload."
        ) from exc

    # --- 2. Parse with csv.DictReader ---------------------------------------
    try:
        reader = csv.DictReader(io.StringIO(text))
    except Exception as exc:
        raise ParseError(f"Could not initialise CSV reader: {exc}") from exc

    # DictReader reads the header on first access to .fieldnames.
    try:
        fieldnames = reader.fieldnames
    except Exception as exc:
        raise ParseError(f"Could not read CSV header: {exc}") from exc

    if fieldnames is None:
        raise ParseError("The uploaded file appears to be empty (no header row found).")

    # Normalise header names for comparison (trim + lowercase).
    normalised_headers = {h.strip().lower() for h in fieldnames}

    missing = REQUIRED_HEADERS - normalised_headers
    if missing:
        raise ParseError(
            f"CSV is missing required column(s): {', '.join(sorted(missing))}. "
            f"Found columns: {', '.join(fieldnames)}."
        )

    # Guard against duplicate column names — csv.DictReader silently keeps
    # only the LAST value for a duplicated column, which can corrupt data.
    header_counts = Counter(h.strip().lower() for h in fieldnames)
    dup_headers = [h for h, c in header_counts.items() if c > 1]
    if dup_headers:
        raise ParseError(
            f"CSV has duplicate column(s): {', '.join(sorted(dup_headers))}. "
            "Please ensure each column name appears only once."
        )

    # --- 3. Read and normalise rows -----------------------------------------
    rows: List[dict] = []
    data_row_index = 0  # initialised here so the except block is never unbound
    try:
        for data_row_index, raw_row in enumerate(reader, start=1):
            row = _normalise_row(raw_row)
            row['_row_num'] = data_row_index
            rows.append(row)
    except csv.Error as exc:
        raise ParseError(f"CSV read error near row {data_row_index}: {exc}") from exc
    except Exception as exc:
        raise ParseError(f"Unexpected error while reading CSV: {exc}") from exc

    return rows


def _normalise_row(raw_row: dict) -> dict:
    """
    Apply normalisation rules to a single raw DictReader row.

    - Strip whitespace from all values.
    - Lowercase 'email' and 'manager_email'.
    - Preserve case for 'employee_id' and 'manager_id'.
    - Extra/unknown columns are carried through unchanged.

    Args:
        raw_row: A dict from csv.DictReader (may have extra columns).

    Returns:
        A new dict with normalised values and no '_row_num' key yet.
    """
    normalised: dict = {}
    for key, value in raw_row.items():
        # DictReader can produce None keys for extra columns beyond the header.
        if key is None:
            continue
        clean_key = key.strip().lower()
        # Strip whitespace from the value; treat None as empty string.
        clean_value = (value or '').strip()

        if clean_key in LOWERCASE_FIELDS:
            clean_value = clean_value.lower()
        # PRESERVE_CASE_FIELDS: already trimmed, case unchanged.

        normalised[clean_key] = clean_value

    return normalised
