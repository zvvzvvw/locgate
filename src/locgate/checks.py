"""QA check rules comparing source and target localization tables."""

from __future__ import annotations

from collections import Counter
import re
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
