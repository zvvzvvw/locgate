"""JSON locale file parser with duplicate-key and UTF-8 BOM checks."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, List, Tuple

from locgate.model import Entry, Finding, LocaleTable


def _detect_and_read(path: Path) -> Tuple[str, bool]:
    raw = path.read_bytes()
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig") if has_bom else raw.decode("utf-8")
    return text, has_bom


class _JsonObj(list):
    """Sentinel wrapper distinguishing JSON objects from JSON arrays."""


def _flatten(obj: _JsonObj, prefix: str = "") -> List[Tuple[str, Any]]:
    out: List[Tuple[str, Any]] = []
    for key, value in obj:
        full = f"{prefix}.{key}" if prefix else key
        if isinstance(value, _JsonObj):
            out.extend(_flatten(value, full))
        else:
            out.append((full, value))
    return out


def parse_json_locale(path: str | Path, locale: str | None = None) -> LocaleTable:
    p = Path(path)
    loc = locale or p.stem
    table = LocaleTable(locale=loc, file=str(p))

    try:
        raw_text, has_bom = _detect_and_read(p)
    except UnicodeDecodeError as exc:
        table.findings.append(
            Finding(
                rule="invalid-encoding",
                severity="error",
                message=f"File is not valid UTF-8: {exc}",
                file=str(p),
                locale=loc,
            )
        )
        return table

    if has_bom:
        table.findings.append(
            Finding(
                rule="utf8-bom",
                severity="warning",
                message="File starts with a UTF-8 BOM; save as UTF-8 without BOM to avoid engine import quirks.",
                file=str(p),
                line=1,
                locale=loc,
            )
        )

    dup_keys: List[str] = []

    def _pairs_hook(pairs: List[Tuple[str, Any]]) -> _JsonObj:
        seen: set[str] = set()
        for k, _ in pairs:
            if k in seen:
                dup_keys.append(k)
            seen.add(k)
        return _JsonObj(pairs)

    try:
        data = json.loads(raw_text, object_pairs_hook=_pairs_hook)
    except json.JSONDecodeError as exc:
        table.findings.append(
            Finding(
                rule="parse-error",
                severity="error",
                message=f"Invalid JSON: {exc.msg}",
                file=str(p),
                line=exc.lineno,
                locale=loc,
            )
        )
        return table

    if not isinstance(data, _JsonObj):
        table.findings.append(
            Finding(
                rule="parse-error",
                severity="error",
                message="Top-level JSON value must be an object mapping keys to strings.",
                file=str(p),
                locale=loc,
            )
        )
        return table

    for dk in dup_keys:
        table.findings.append(
            Finding(
                rule="duplicate-key",
                severity="error",
                message=f"Duplicate JSON object key '{dk}'.",
                file=str(p),
                locale=loc,
                key=dk,
            )
        )

    for full_key, val in _flatten(data):
        if val is None:
            text = ""
        elif isinstance(val, str):
            text = val
        else:
            table.findings.append(
                Finding(
                    rule="invalid-value",
                    severity="error",
                    message=f"Key '{full_key}' must be a string, got {type(val).__name__}.",
                    file=str(p),
                    locale=loc,
                    key=full_key,
                )
            )
            continue

        if full_key in table.entries:
            table.findings.append(
                Finding(
                    rule="duplicate-key",
                    severity="error",
                    message=f"Duplicate flattened key '{full_key}'.",
                    file=str(p),
                    locale=loc,
                    key=full_key,
                )
            )
        table.entries[full_key] = Entry(key=full_key, text=text, locale=loc, file=str(p))

    return table
