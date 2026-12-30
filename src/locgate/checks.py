"""QA check rules comparing source and target localization tables."""

from __future__ import annotations

from collections import Counter
import re
import unicodedata
from typing import Dict, List, Tuple

from locgate.model import Finding, LocaleTable

# Ignore escaped {{...}} and %%.
_BRACE_RE = re.compile(r"(?<!\{)\{([A-Za-z_][A-Za-z0-9_]*|\d+)(?:[:!][^{}]+)?\}(?!\})")
_PRINTF_RE = re.compile(r"(?<!%)%(?:\d+\$)?[+#0\- ]*\d*(?:\.\d+)?[diuoxXeEfFgGcrs]")


def extract_placeholders(text: str) -> Counter[str]:
    """Extract brace ({name}, {0}) and printf (%s, %d, %.1f) placeholder tokens."""
    scrubbed = text.replace("{{", "").replace("}}", "").replace("%%", "")
    tokens: Counter[str] = Counter()
    for m in _BRACE_RE.finditer(scrubbed):
        tokens[f"{{{m.group(1)}}}"] += 1
    for m in _PRINTF_RE.finditer(scrubbed):
        tokens[m.group(0)] += 1
    return tokens


def check_placeholders(source: LocaleTable, target: LocaleTable) -> List[Finding]:
    """Ensure target translations preserve all source placeholder tokens (order-independent)."""
    findings: List[Finding] = []
    for key, src_entry in source.entries.items():
        tgt_entry = target.entries.get(key)
        if tgt_entry is None:
            continue
        expected = extract_placeholders(src_entry.text)
        candidates: List[Tuple[str, str]] = []
        if tgt_entry.plural_forms:
            for form_idx, form_text in sorted(tgt_entry.plural_forms.items()):
                if form_text.strip():
                    candidates.append((f"[{form_idx}]", form_text))
        elif tgt_entry.text.strip():
            candidates.append(("", tgt_entry.text))

        for suffix, text in candidates:
            actual = extract_placeholders(text)
            if actual != expected:
                missing = sorted((expected - actual).elements())
                extra = sorted((actual - expected).elements())
                parts = []
                if missing:
                    parts.append(f"missing {missing}")
                if extra:
                    parts.append(f"extra {extra}")
                findings.append(
                    Finding(
                        rule="placeholder-mismatch",
                        severity="error",
                        message=f"Placeholder mismatch in '{key}{suffix}' ({target.locale}): {', '.join(parts)}.",
                        file=tgt_entry.file,
                        line=tgt_entry.line,
                        locale=target.locale,
                        key=key,
                    )
                )
    return findings


_BBCODE_RE = re.compile(r"\[(\/?)([A-Za-z][A-Za-z0-9_]*)(?:=[^\]]*|\s+[^\]]*)?\]")
_RICHTEXT_RE = re.compile(r"<(\/?)([A-Za-z][A-Za-z0-9_]*)(?:=[^>]*|\s+[^>]*)?(\/?)>")
_SELF_CLOSING_BBCODE = frozenset({"br", "img", "hr", "lb", "rb"})
_SELF_CLOSING_HTML = frozenset({"br", "hr", "img", "sprite", "space"})
_KNOWN_BBCODE_TAGS = frozenset({
    "b", "i", "u", "s", "code", "center", "right", "left", "fill",
    "indent", "url", "color", "bgcolor", "fgcolor", "font", "font_size",
    "outline_size", "outline_color", "table", "cell", "ul", "ol",
    "wave", "tornado", "shake", "fade", "rainbow", "pulse", "hint",
    "img", "br", "hr", "lb", "rb",
})
_KNOWN_RICHTEXT_TAGS = frozenset({
    "b", "i", "u", "s", "color", "size", "mark", "sup", "sub", "alpha",
    "align", "cspace", "font", "indent", "line-height", "link", "noparse",
    "nobr", "style", "uppercase", "lowercase", "smallcaps", "br", "hr",
    "img", "sprite", "space",
})


def _validate_tag_stack(
    text: str,
    pattern: re.Pattern[str],
    known: frozenset[str],
    self_closing: frozenset[str],
    *,
    is_html: bool = False,
) -> Tuple[List[str], Counter[str]]:
    scrubbed = text.replace("[[", "").replace("]]", "") if not is_html else text
    stack: List[str] = []
    errors: List[str] = []
    seen: Counter[str] = Counter()

    for m in pattern.finditer(scrubbed):
        closing = bool(m.group(1))
        name = m.group(2).lower()
        if name not in known:
            continue
        self_close_slash = is_html and bool(m.group(3))
        if name in self_closing or self_close_slash:
            seen[name] += 1
            continue
        if closing:
            if not stack:
                errors.append(f"unexpected closing tag '{m.group(0)}'")
            elif stack[-1] != name:
                errors.append(f"mismatched closing tag '{m.group(0)}' (expected closing '{stack[-1]}')")
                if name in stack:
                    while stack and stack[-1] != name:
                        stack.pop()
                    stack.pop()
            else:
                stack.pop()
        else:
            stack.append(name)
            seen[name] += 1

    for unclosed in stack:
        errors.append(f"unclosed tag '{unclosed}'")
    return errors, seen


def check_markup_tags(source: LocaleTable, target: LocaleTable) -> List[Finding]:
    """Validate BBCode (Godot) and rich-text XML (Unity/TMP) tag balance and parity."""
    findings: List[Finding] = []
    for key, src_entry in source.entries.items():
        tgt_entry = target.entries.get(key)
        if tgt_entry is None or not tgt_entry.text.strip():
            continue

        _, src_bb = _validate_tag_stack(src_entry.text, _BBCODE_RE, _KNOWN_BBCODE_TAGS, _SELF_CLOSING_BBCODE)
        _, src_rt = _validate_tag_stack(src_entry.text, _RICHTEXT_RE, _KNOWN_RICHTEXT_TAGS, _SELF_CLOSING_HTML, is_html=True)

        bb_errs, tgt_bb = _validate_tag_stack(tgt_entry.text, _BBCODE_RE, _KNOWN_BBCODE_TAGS, _SELF_CLOSING_BBCODE)
        rt_errs, tgt_rt = _validate_tag_stack(tgt_entry.text, _RICHTEXT_RE, _KNOWN_RICHTEXT_TAGS, _SELF_CLOSING_HTML, is_html=True)

        for err in bb_errs + rt_errs:
            findings.append(
                Finding(
                    rule="broken-tag",
                    severity="error",
                    message=f"Markup error in '{key}' ({target.locale}): {err}.",
                    file=tgt_entry.file,
                    line=tgt_entry.line,
                    locale=target.locale,
                    key=key,
                )
            )

        if src_bb != tgt_bb or src_rt != tgt_rt:
            findings.append(
                Finding(
                    rule="tag-mismatch",
                    severity="warning",
                    message=f"Markup tag set differs in '{key}' ({target.locale}).",
                    file=tgt_entry.file,
                    line=tgt_entry.line,
                    locale=target.locale,
                    key=key,
                )
            )

    return findings


def check_whitespace_and_escapes(source: LocaleTable, target: LocaleTable) -> List[Finding]:
    """Warn on newline/tab count drift or accidental leading/trailing spaces."""
    findings: List[Finding] = []
    for key, src_entry in source.entries.items():
        tgt_entry = target.entries.get(key)
        if tgt_entry is None or not tgt_entry.text:
            continue
        src_text = src_entry.text
        tgt_text = tgt_entry.text
        if not src_text.strip() or not tgt_text.strip():
            continue

        if src_text.count("\n") != tgt_text.count("\n"):
            findings.append(
                Finding(
                    rule="newline-mismatch",
                    severity="warning",
                    message=(
                        f"Newline count differs in '{key}' ({target.locale}): "
                        f"source={src_text.count(chr(10))}, target={tgt_text.count(chr(10))}."
                    ),
                    file=tgt_entry.file,
                    line=tgt_entry.line,
                    locale=target.locale,
                    key=key,
                )
            )

        if src_text.count("\\n") != tgt_text.count("\\n"):
            findings.append(
                Finding(
                    rule="escaped-newline-mismatch",
                    severity="warning",
                    message=(
                        f"Escaped '\\n' count differs in '{key}' ({target.locale}): "
                        f"source={src_text.count(chr(92) + 'n')}, target={tgt_text.count(chr(92) + 'n')}."
                    ),
                    file=tgt_entry.file,
                    line=tgt_entry.line,
                    locale=target.locale,
                    key=key,
                )
            )

        src_lead = len(src_text) - len(src_text.lstrip(" "))
        tgt_lead = len(tgt_text) - len(tgt_text.lstrip(" "))
        src_trail = len(src_text) - len(src_text.rstrip(" "))
        tgt_trail = len(tgt_text) - len(tgt_text.rstrip(" "))
        if (src_lead > 0) != (tgt_lead > 0) or (src_trail > 0) != (tgt_trail > 0):
            findings.append(
                Finding(
                    rule="edge-whitespace",
                    severity="warning",
                    message=f"Leading/trailing space mismatch in '{key}' ({target.locale}).",
                    file=tgt_entry.file,
                    line=tgt_entry.line,
                    locale=target.locale,
                    key=key,
                )
            )
    return findings


def _visible_text(text: str) -> str:
    """Strip markup tags so UI expansion checks measure rendered text only."""
    cleaned = _BBCODE_RE.sub("", text)
    cleaned = _RICHTEXT_RE.sub("", cleaned)
    return cleaned


def display_width(text: str) -> float:
    """Estimate rendered width with East Asian Wide/Fullwidth characters weighted at 1.8."""
    total = 0.0
    for ch in _visible_text(text):
        ea = unicodedata.east_asian_width(ch)
        if ea in ("W", "F"):
            total += 1.8
        else:
            total += 1.0
    return total


def check_text_expansion(
    source: LocaleTable,
    target: LocaleTable,
    *,
    max_ratio: float = 1.45,
    min_source_width: float = 8.0,
) -> List[Finding]:
    """Flag translations that significantly exceed source visual width (UI overflow risk)."""
    findings: List[Finding] = []
    for key, src_entry in source.entries.items():
        tgt_entry = target.entries.get(key)
        if tgt_entry is None or not tgt_entry.text.strip():
            continue
        src_w = display_width(src_entry.text)
        if src_w < min_source_width:
            continue
        tgt_w = display_width(tgt_entry.text)
        ratio = tgt_w / src_w
        if ratio > max_ratio:
            findings.append(
                Finding(
                    rule="text-expansion",
                    severity="warning",
                    message=(
                        f"Text expansion {ratio:.2f}x in '{key}' ({target.locale}) "
                        f"exceeds {max_ratio:.2f}x limit (src={src_w:.1f}, tgt={tgt_w:.1f})."
                    ),
                    file=tgt_entry.file,
                    line=tgt_entry.line,
                    locale=target.locale,
                    key=key,
                )
            )
    return findings


def check_key_parity(source: LocaleTable, target: LocaleTable) -> List[Finding]:
    """Check for missing, empty, and orphan keys relative to the source locale."""
    findings: List[Finding] = []

    for key, src_entry in source.entries.items():
        tgt_entry = target.entries.get(key)
        if tgt_entry is None:
            findings.append(
                Finding(
                    rule="missing-key",
                    severity="error",
                    message=f"Key '{key}' is missing in locale '{target.locale}'.",
                    file=target.file,
                    line=0,
                    locale=target.locale,
                    key=key,
                )
            )
            continue

        if src_entry.text.strip() and not tgt_entry.text.strip() and not tgt_entry.plural_forms:
            findings.append(
                Finding(
                    rule="empty-translation",
                    severity="warning",
                    message=f"Key '{key}' is empty in locale '{target.locale}'.",
                    file=tgt_entry.file,
                    line=tgt_entry.line,
                    locale=target.locale,
                    key=key,
                )
            )

    for key, tgt_entry in target.entries.items():
        if key not in source.entries:
            findings.append(
                Finding(
                    rule="orphan-key",
                    severity="warning",
                    message=f"Key '{key}' exists in '{target.locale}' but not in source '{source.locale}'.",
                    file=tgt_entry.file,
                    line=tgt_entry.line,
                    locale=target.locale,
                    key=key,
                )
            )

    return findings
