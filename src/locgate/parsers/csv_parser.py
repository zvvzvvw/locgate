"""CSV locale table parser supporting Godot multi-locale and Yarn Spinner exports."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Dict, List

from locgate.model import Entry, Finding, LocaleTable

_META_COLUMNS = frozenset({
    "original",
    "file",
    "node",
    "linenumber",
    "line_number",
    "lock",
    "comment",
    "comments",
    "context",
    "source",
})
_KEY_HEADERS = ("keys", "key", "id")


def parse_csv_locales(
    path: str | Path,
    *,
    key_column: str | None = None,
) -> Dict[str, LocaleTable]:
    """Parse a multi-locale CSV table into a dict of locale -> LocaleTable.

    Flags UTF-8 BOMs, Excel semicolon delimiters, duplicate keys, and ragged rows.
    """
    p = Path(path)
    raw = p.read_bytes()
    has_bom = raw.startswith(b"\xef\xbb\xbf")

    try:
        text = raw.decode("utf-8-sig") if has_bom else raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        err_table = LocaleTable(locale="", file=str(p))
        err_table.findings.append(
            Finding(
                rule="invalid-encoding",
                severity="error",
                message=f"File is not valid UTF-8: {exc}",
                file=str(p),
            )
        )
        return {"": err_table}

    shared_findings: List[Finding] = []
    if has_bom:
        shared_findings.append(
            Finding(
                rule="utf8-bom",
                severity="warning",
                message="CSV starts with a UTF-8 BOM; re-save as UTF-8 without BOM for Godot.",
                file=str(p),
                line=1,
            )
        )

    first_line = text.splitlines()[0] if text.splitlines() else ""
    if first_line and ";" in first_line and "," not in first_line:
        shared_findings.append(
            Finding(
                rule="wrong-delimiter",
                severity="error",
                message="CSV appears to use ';' instead of ',' (common Excel regional export bug).",
                file=str(p),
                line=1,
            )
        )
        err_table = LocaleTable(locale="", file=str(p), findings=shared_findings)
        return {"": err_table}

    reader = csv.reader(io.StringIO(text, newline=""))
    rows = list(reader)
    if not rows or not any(cell.strip() for cell in rows[0]):
        err_table = LocaleTable(locale="", file=str(p), findings=shared_findings)
        err_table.findings.append(
            Finding(
                rule="parse-error",
                severity="error",
                message="CSV is empty or missing a header row.",
                file=str(p),
                line=1,
            )
        )
        return {"": err_table}

    headers = [h.strip() for h in rows[0]]
    lower_headers = [h.lower() for h in headers]

    if key_column is not None:
        if key_column not in headers:
            err_table = LocaleTable(locale="", file=str(p), findings=shared_findings)
            err_table.findings.append(
                Finding(
                    rule="parse-error",
                    severity="error",
                    message=f"Key column '{key_column}' not found in header {headers}.",
                    file=str(p),
                    line=1,
                )
            )
            return {"": err_table}
        key_idx = headers.index(key_column)
    else:
        key_idx = -1
        for candidate in _KEY_HEADERS:
            if candidate in lower_headers:
                key_idx = lower_headers.index(candidate)
                break
        if key_idx < 0:
            key_idx = 0

    locale_cols: List[tuple[int, str]] = []
    seen_headers: set[str] = set()
    for idx, col_name in enumerate(headers):
        if idx == key_idx or not col_name:
            continue
        if col_name.lower() in _META_COLUMNS:
            continue
        if col_name in seen_headers:
            shared_findings.append(
                Finding(
                    rule="duplicate-column",
                    severity="error",
                    message=f"Duplicate CSV locale column '{col_name}'.",
                    file=str(p),
                    line=1,
                )
            )
            continue
        seen_headers.add(col_name)
        locale_cols.append((idx, col_name))

    if not locale_cols:
        err_table = LocaleTable(locale="", file=str(p), findings=shared_findings)
        err_table.findings.append(
            Finding(
                rule="parse-error",
                severity="error",
                message="No locale columns found in CSV header.",
                file=str(p),
                line=1,
            )
        )
        return {"": err_table}

    # Yarn Spinner single-locale CSV uses column "text"; map it to file stem.
    tables: Dict[str, LocaleTable] = {}
    for _, col_name in locale_cols:
        loc_name = p.stem if col_name.lower() == "text" and len(locale_cols) == 1 else col_name
        tables[loc_name] = LocaleTable(locale=loc_name, file=str(p))

    if shared_findings:
        first_loc = next(iter(tables))
        tables[first_loc].findings.extend(shared_findings)

    expected_len = len(headers)
    seen_keys: set[str] = set()
    for line_no, row in enumerate(rows[1:], start=2):
        if not any(cell.strip() for cell in row):
            continue
        if len(row) != expected_len:
            first_loc = next(iter(tables))
            tables[first_loc].findings.append(
                Finding(
                    rule="ragged-row",
                    severity="error",
                    message=f"Expected {expected_len} columns, got {len(row)}.",
                    file=str(p),
                    line=line_no,
                )
            )
        key = row[key_idx].strip() if key_idx < len(row) else ""
        if not key:
            first_loc = next(iter(tables))
            tables[first_loc].findings.append(
                Finding(
                    rule="empty-key",
                    severity="error",
                    message="Row has an empty localization key.",
                    file=str(p),
                    line=line_no,
                )
            )
            continue
        if key in seen_keys:
            first_loc = next(iter(tables))
            tables[first_loc].findings.append(
                Finding(
                    rule="duplicate-key",
                    severity="error",
                    message=f"Duplicate CSV key '{key}'.",
                    file=str(p),
                    line=line_no,
                    key=key,
                )
            )
        seen_keys.add(key)

        for col_idx, col_name in locale_cols:
            loc_name = p.stem if col_name.lower() == "text" and len(locale_cols) == 1 else col_name
            val = row[col_idx] if col_idx < len(row) else ""
            tables[loc_name].entries[key] = Entry(
                key=key,
                text=val,
                locale=loc_name,
                file=str(p),
                line=line_no,
            )

    return tables
