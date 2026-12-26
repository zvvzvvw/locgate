"""QA check rules comparing source and target localization tables."""

from __future__ import annotations

from typing import List

from locgate.model import Finding, LocaleTable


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
