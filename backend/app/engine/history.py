"""실행 이력과 전기 대비 비교.

A run is saved when its Excel file is downloaded: that is the moment a result is used. Comparing two runs of
the same job matches output sheets by title and rows by their key, then reports the change per number,
the rows that are new this time and the rows that are gone.
"""
from __future__ import annotations

from typing import Any

from .aliases import norm
from .run import RATIO_RE, _round, is_number

KEEP = ("title", "kind", "group_labels", "measure_labels", "labels", "numeric", "rows", "check_status", "chart")


def compact(result: dict[str, Any]) -> dict[str, Any]:
    """What a run keeps: the numbers and their keys, not the per-file reports and check messages."""
    sheets = []
    for s in result["sheets"]:
        kept = {k: s[k] for k in KEEP if k in s}
        kept["files"] = [{"file": f["file"], "district": f["district"], "included": f["included"]} for f in s["files"]]
        sheets.append(kept)
    return {"name": result.get("name"), "check_status": result.get("check_status"), "sheets": sheets}


def _key(*parts: Any) -> str:
    return "|".join(str(_round(float(p))) if is_number(p) else norm(p) for p in parts)


def _delta(cur: Any, base: Any) -> float | int | None:
    if is_number(cur) and is_number(base):
        return _round(cur - base)
    return None


def _aggregate_keys(sheet: dict[str, Any]) -> list[str]:
    return [_key(r["district"], *r["groups"]) for r in sheet["rows"]]


def _rows_keys(sheet: dict[str, Any]) -> list[str]:
    """totals: one total row per file, so 분구 + its position; list: 분구 + the first text column (e.g. 관로번호)."""
    if sheet["kind"] == "totals":
        seen: dict[str, int] = {}
        keys = []
        for r in sheet["rows"]:
            n = seen.get(r["district"] or "", 0)
            seen[r["district"] or ""] = n + 1
            keys.append(_key(r["district"], n))
        return keys
    text_col = next((i for i, numeric in enumerate(sheet.get("numeric", [])) if not numeric), None)
    if text_col is None:
        return [_key(r["district"], r["file"], r["row"]) for r in sheet["rows"]]
    return [_key(r["district"], r["values"][text_col]) for r in sheet["rows"]]


def _labels(sheet: dict[str, Any]) -> list[str]:
    return sheet["measure_labels"] if sheet["kind"] == "aggregate" else sheet["labels"]


def _totals(sheet: dict[str, Any]) -> list[float | int | None]:
    labels = _labels(sheet)
    out = []
    for j, label in enumerate(labels):
        nums = [r["values"][j] for r in sheet["rows"] if is_number(r["values"][j])]
        numeric = sheet["kind"] == "aggregate" or (sheet.get("numeric") or [False] * len(labels))[j]
        out.append(_round(sum(nums)) if numeric and nums and not RATIO_RE.search(label) else None)
    return out


def compare_sheet(cur: dict[str, Any], base: dict[str, Any]) -> dict[str, Any]:
    if cur["kind"] != base["kind"]:
        return {"title": cur["title"], "comparable": False, "reason": "직전 회차와 시트 종류가 달라요"}
    keys_fn = _aggregate_keys if cur["kind"] == "aggregate" else _rows_keys
    cur_keys, base_keys = keys_fn(cur), keys_fn(base)
    base_rows = dict(zip(base_keys, base["rows"]))
    labels, base_labels = _labels(cur), _labels(base)
    base_pos = [base_labels.index(l) if l in base_labels else None for l in labels]

    rows = []
    for key, row in zip(cur_keys, cur["rows"]):
        old = base_rows.get(key)
        if old is None:
            rows.append({"status": "new", "deltas": [None] * len(labels)})
            continue
        deltas = [_delta(v, old["values"][p]) if p is not None else None for v, p in zip(row["values"], base_pos)]
        changed = any(d not in (None, 0) for d in deltas)
        rows.append({"status": "changed" if changed else "same", "deltas": deltas})

    cur_set = set(cur_keys)
    gone = []
    for key, row in zip(base_keys, base["rows"]):
        if key in cur_set:
            continue
        item = {"district": row["district"], "values": row["values"], "labels": base_labels}
        if cur["kind"] == "aggregate":
            item["groups"] = row["groups"]
        else:
            item["file"] = row.get("file")
        gone.append(item)

    cur_tot, base_tot = _totals(cur), _totals(base)
    total_deltas = [_delta(c, base_tot[p]) if p is not None else None for c, p in zip(cur_tot, base_pos)]
    return {"title": cur["title"], "comparable": True, "rows": rows, "gone": gone,
            "totals": {"current": cur_tot, "base": [base_tot[p] if p is not None else None for p in base_pos],
                       "delta": total_deltas},
            "missing_labels": [l for l, p in zip(labels, base_pos) if p is None]}


def compare(current: dict[str, Any], base: dict[str, Any]) -> list[dict[str, Any]]:
    """Current run result vs a saved run (either full or compact); sheets matched by title."""
    base_by_title = {norm(s["title"]): s for s in base["sheets"]}
    out = []
    for s in current["sheets"]:
        b = base_by_title.get(norm(s["title"]))
        out.append(compare_sheet(s, b) if b else
                   {"title": s["title"], "comparable": False, "reason": "직전 회차에 같은 이름의 시트가 없어요"})
    return out
