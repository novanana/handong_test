"""실행 전 점검: before running a saved job on new files, find every sheet, column and filter value it
names that the files don't have (even through the 별칭 사전), with the closest candidates to map it to."""
from __future__ import annotations

from typing import Any

from .aliases import AliasBook, candidates, norm
from .run import Names, SourceFile, SpecError, find_table, is_number, resolve_column
from .spec import Job, OutputSheet

VALUE_OPS = {"in", "not_in", "eq", "ne"}


def _column_uses(sheet: OutputSheet) -> dict[str, list[str]]:
    """Column name -> where the job uses it (shown to the user)."""
    uses: dict[str, list[str]] = {}

    def add(ref: str | None, where: str) -> None:
        if ref:
            uses.setdefault(ref, [])
            if where not in uses[ref]:
                uses[ref].append(where)

    for f in sheet.filters:
        add(f.column, "조건")
    for g in sheet.group_by:
        add(g, "묶음 기준")
    for m in sheet.measures:
        add(m.column, "합산 열")
    for c in sheet.columns:
        add(c, "보일 열")
    return uses


def check_job(job: Job, files: list[SourceFile], book: AliasBook) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for index, sheet in enumerate(job.sheets):
        names = Names.of(sheet, book)
        base = {"sheet_index": index, "sheet_title": sheet.title, "category": sheet.source.category,
                "sheet": sheet.source.sheet}
        scoped = [f for f in files if norm(f.category) == norm(sheet.source.category)]
        if not scoped:
            issues.append({**base, "kind": "missing_category", "level": "error", "name": sheet.source.category,
                           "files": [], "candidates": sorted({f.category or "기타" for f in files}), "used_in": []})
            continue

        tables: list[tuple[SourceFile, dict[str, Any]]] = []
        no_sheet = []
        for f in scoped:
            t = find_table(f, sheet.source.sheet, sheet.source.table, names.sheets())
            if t is None:
                no_sheet.append(f)
            else:
                tables.append((f, t))
        if no_sheet:
            options = {s["name"] for f in no_sheet for s in f.parsed["sheets"]}
            issues.append({**base, "kind": "missing_sheet", "level": "error", "name": sheet.source.sheet,
                           "files": [f.name for f in no_sheet], "candidates": candidates(sheet.source.sheet, options),
                           "options": sorted(options), "used_in": ["원본 시트"]})

        for ref, used_in in _column_uses(sheet).items():
            failing, ambiguous = [], None
            for f, t in tables:
                try:
                    resolve_column(t, ref, names.columns(ref))
                except SpecError as exc:
                    if "여러 개" in str(exc):
                        ambiguous = str(exc)
                    failing.append((f, t))
            if failing:
                options = {c["label"] for _, t in failing for c in t["columns"]}
                issues.append({**base, "kind": "missing_column", "level": "error", "name": ref,
                               "files": [f.name for f, _ in failing], "used_in": used_in,
                               "candidates": candidates(ref, options), "options": sorted(options),
                               "note": ambiguous})

        for flt in sheet.filters:
            if flt.op not in VALUE_OPS or not flt.values:
                continue
            seen: set[str] = set()
            raw: set[str] = set()
            for f, t in tables:
                try:
                    col = resolve_column(t, flt.column, names.columns(flt.column))
                except SpecError:
                    continue
                for r in t["rows"]:
                    v = r["values"][col.position]
                    if v is not None and v != "":
                        seen.add(norm(v))
                        raw.add(str(v) if is_number(v) else norm(v))
            if not seen:
                continue
            for value in flt.values:
                known = {norm(value), *(norm(a) for a in names.values(flt.column, value))}
                if not known & seen:
                    issues.append({**base, "kind": "missing_value", "level": "warn", "name": str(value),
                                   "column": flt.column, "files": [], "used_in": ["조건 값"],
                                   "candidates": candidates(str(value), raw), "options": sorted(raw)[:200]})
    return _merge(issues)


def _merge(issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One alias fixes a name everywhere it is used, so report each missing name once."""
    merged: dict[tuple, dict[str, Any]] = {}
    for issue in issues:
        key = (issue["kind"], norm(issue["category"]), norm(issue["sheet"]), norm(issue["name"]),
               norm(issue.get("column", "")))
        uses = [f"{issue['sheet_title']}: {u}" for u in issue["used_in"]]
        if key not in merged:
            merged[key] = {**issue, "sheet_titles": [issue["sheet_title"]], "used_in": uses}
            continue
        m = merged[key]
        m["sheet_titles"] += [t for t in [issue["sheet_title"]] if t not in m["sheet_titles"]]
        m["used_in"] += [u for u in uses if u not in m["used_in"]]
        m["files"] += [f for f in issue["files"] if f not in m["files"]]
    return list(merged.values())
