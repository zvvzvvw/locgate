"""Lightweight gettext PO/POT parser covering fuzzy flags and plural forms."""

from __future__ import annotations

import ast
from pathlib import Path
import re
from typing import Dict, List, Optional

from locgate.model import Entry, Finding, LocaleTable

_PLURAL_RE = re.compile(r"^msgstr\[(\d+)\]\s+(.*)$")


def _unquote_po_string(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith('"') and raw.endswith('"'):
        try:
            return str(ast.literal_eval(raw))
        except (ValueError, SyntaxError):
            return raw[1:-1].replace('\\"', '"').replace("\\n", "\n").replace("\\t", "\t")
    return raw


def parse_po_locale(path: str | Path, locale: str | None = None) -> LocaleTable:
    p = Path(path)
    loc = locale or p.stem
    table = LocaleTable(locale=loc, file=str(p))

    raw = p.read_bytes()
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    try:
        text = raw.decode("utf-8-sig") if has_bom else raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        table.findings.append(
            Finding(
                rule="invalid-encoding",
                severity="error",
                message=f"PO file is not valid UTF-8: {exc}",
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
                message="PO file starts with a UTF-8 BOM.",
                file=str(p),
                line=1,
                locale=loc,
            )
        )

    blocks = re.split(r"\r?\n\s*\r?\n", text)
    line_cursor = 1

    for block in blocks:
        lines = block.splitlines()
        block_start = line_cursor
        line_cursor += len(lines) + 1
        if not lines:
            continue

        msgctxt: Optional[str] = None
        msgid: Optional[str] = None
        msgid_plural: Optional[str] = None
        msgstr: Optional[str] = None
        plurals: Dict[int, str] = {}
        fuzzy = False
        active_field: Optional[str] = None
        active_plural_idx: Optional[int] = None

        for raw_line in lines:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith("#,"):
                flags = {f.strip() for f in line[2:].split(",")}
                if "fuzzy" in flags:
                    fuzzy = True
                continue
            if line.startswith("#"):
                continue

            if line.startswith("msgctxt "):
                msgctxt = _unquote_po_string(line[8:])
                active_field = "msgctxt"
                active_plural_idx = None
            elif line.startswith("msgid_plural "):
                msgid_plural = _unquote_po_string(line[13:])
                active_field = "msgid_plural"
                active_plural_idx = None
            elif line.startswith("msgid "):
                msgid = _unquote_po_string(line[6:])
                active_field = "msgid"
                active_plural_idx = None
            elif line.startswith("msgstr "):
                msgstr = _unquote_po_string(line[7:])
                active_field = "msgstr"
                active_plural_idx = None
            elif (pm := _PLURAL_RE.match(line)) is not None:
                active_plural_idx = int(pm.group(1))
                plurals[active_plural_idx] = _unquote_po_string(pm.group(2))
                active_field = "plural"
            elif line.startswith('"') and line.endswith('"'):
                chunk = _unquote_po_string(line)
                if active_field == "msgctxt" and msgctxt is not None:
                    msgctxt += chunk
                elif active_field == "msgid" and msgid is not None:
                    msgid += chunk
                elif active_field == "msgid_plural" and msgid_plural is not None:
                    msgid_plural += chunk
                elif active_field == "msgstr" and msgstr is not None:
                    msgstr += chunk
                elif active_field == "plural" and active_plural_idx is not None:
                    plurals[active_plural_idx] += chunk

        if msgid is None or msgid == "":
            continue

        key = f"{msgctxt}\x04{msgid}" if msgctxt else msgid
        value_text = msgstr if msgstr is not None else plurals.get(0, "")

        if fuzzy:
            table.findings.append(
                Finding(
                    rule="fuzzy-entry",
                    severity="warning",
                    message=f"PO entry '{key}' is marked fuzzy in '{loc}'.",
                    file=str(p),
                    line=block_start,
                    locale=loc,
                    key=key,
                )
            )

        if msgid_plural is not None and plurals:
            empty_forms = [idx for idx, txt in sorted(plurals.items()) if not txt.strip()]
            if empty_forms:
                table.findings.append(
                    Finding(
                        rule="missing-plural",
                        severity="warning",
                        message=f"Plural form(s) {empty_forms} empty for '{key}' in '{loc}'.",
                        file=str(p),
                        line=block_start,
                        locale=loc,
                        key=key,
                    )
                )

        if key in table.entries:
            table.findings.append(
                Finding(
                    rule="duplicate-key",
                    severity="error",
                    message=f"Duplicate PO msgid '{key}'.",
                    file=str(p),
                    line=block_start,
                    locale=loc,
                    key=key,
                )
            )

        table.entries[key] = Entry(
            key=key,
            text=value_text,
            locale=loc,
            file=str(p),
            line=block_start,
            plural_forms=plurals,
            fuzzy=fuzzy,
        )

    return table
