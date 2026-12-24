"""Core data structures for parsed localization entries and QA findings."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_USAGE_ERROR = 2


@dataclass(frozen=True)
class Entry:
    key: str
    text: str
    locale: str
    file: str
    line: int = 1
    plural_forms: Dict[int, str] = field(default_factory=dict)
    fuzzy: bool = False
    comment: str = ""


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str  # "error" | "warning"
    message: str
    file: str = ""
    line: int = 0
    locale: str = ""
    key: str = ""

    def fingerprint(self) -> str:
        """Stable identifier used by baseline suppression files."""
        return f"{self.rule}|{self.locale}|{self.key}|{self.file}"

    def to_dict(self) -> dict:
        return {
            "rule": self.rule,
            "severity": self.severity,
            "message": self.message,
            "file": self.file,
            "line": self.line,
            "locale": self.locale,
            "key": self.key,
            "fingerprint": self.fingerprint(),
        }


@dataclass
class LocaleTable:
    locale: str
    file: str
    entries: Dict[str, Entry] = field(default_factory=dict)
    findings: List[Finding] = field(default_factory=list)
    meta: Dict[str, Optional[str]] = field(default_factory=dict)
