"""별칭 사전: names written in a saved job → the names the new files actually use.

The job itself is never rewritten, so old and new files can be mixed in one batch.
"""
from __future__ import annotations

import difflib
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Iterable


def norm(v: Any) -> str:
    return re.sub(r"\s+", "", str(v)) if v is not None else ""


@dataclass
class AliasBook:
    sheets: dict[str, list[str]] = field(default_factory=dict)  # (category|sheet) -> aliases
    columns: dict[str, list[str]] = field(default_factory=dict)  # (category|sheet|column) -> aliases
    values: dict[str, list[str]] = field(default_factory=dict)  # (category|sheet|column|value) -> aliases

    @staticmethod
    def key(*parts: Any) -> str:
        return "|".join(norm(p) for p in parts)

    @classmethod
    def from_rows(cls, rows: Iterable[dict[str, Any]]) -> "AliasBook":
        book = cls(defaultdict(list), defaultdict(list), defaultdict(list))
        for r in rows:
            if r["kind"] == "sheet":
                book.sheets[cls.key(r["category"], r["canonical"])].append(r["alias"])
            elif r["kind"] == "column":
                book.columns[cls.key(r["category"], r["sheet"], r["canonical"])].append(r["alias"])
            elif r["kind"] == "value":
                book.values[cls.key(r["category"], r["sheet"], r["column_name"], r["canonical"])].append(r["alias"])
        return book

    def sheet_aliases(self, category: str, sheet: str) -> list[str]:
        return self.sheets.get(self.key(category, sheet), [])

    def column_aliases(self, category: str, sheet: str, column: str) -> list[str]:
        return self.columns.get(self.key(category, sheet, column), [])

    def value_aliases(self, category: str, sheet: str, column: str, value: Any) -> list[str]:
        return self.values.get(self.key(category, sheet, column, value), [])


EMPTY = AliasBook()


def similarity(a: str, b: str) -> float:
    """0..1, character based; containment ("부분굴착(m)" in "부분굴착연장(m)") scores high."""
    a, b = norm(a).lower(), norm(b).lower()
    if not a or not b:
        return 0.0
    score = difflib.SequenceMatcher(None, a, b).ratio()
    if a in b or b in a:
        score = max(score, 0.75 + 0.25 * min(len(a), len(b)) / max(len(a), len(b)))
    return score


def candidates(target: str, options: Iterable[Any], limit: int = 5, floor: float = 0.3) -> list[str]:
    seen: dict[str, float] = {}
    for o in options:
        if o is None or str(o) in seen:
            continue
        s = similarity(target, str(o))
        if s >= floor:
            seen[str(o)] = s
    return [o for o, _ in sorted(seen.items(), key=lambda kv: -kv[1])[:limit]]
