"""Run a 조회 명세 over the parsed files of an upload batch.

Numbers are computed here, in code. The result keeps, per file, how many rows were included and why
the others were left out, so the screen can show it next to the numbers.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable

from .spec import Filter, Job, Measure, OutputSheet


class SpecError(ValueError):
    """The 명세 refers to something that is not in the files (shown to the user as is)."""


def norm(v: Any) -> str:
    return re.sub(r"\s+", "", str(v)) if v is not None else ""


def is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


@dataclass
class SourceFile:
    """A parsed file as the engine sees it."""
    id: str
    name: str
    district: str | None
    category: str | None
    parsed: dict[str, Any]


@dataclass
class ColumnRef:
    position: int  # index into the table's value list
    label: str
    name: str


def find_table(f: SourceFile, sheet: str, table: int) -> dict[str, Any] | None:
    s = next((s for s in f.parsed["sheets"] if norm(s["name"]) == norm(sheet)), None)
    if s is None or table >= len(s["tables"]):
        return None
    return s["tables"][table]


def resolve_column(table: dict[str, Any], ref: str) -> ColumnRef:
    """Find a column by its full label, then by its short name when that is unambiguous."""
    cols = table["columns"]
    target = norm(ref)
    for i, c in enumerate(cols):
        if norm(c["label"]) == target:
            return ColumnRef(i, c["label"], c["name"])
    by_name = [(i, c) for i, c in enumerate(cols) if norm(c["name"]) == target]
    if len(by_name) == 1:
        i, c = by_name[0]
        return ColumnRef(i, c["label"], c["name"])
    if len(by_name) > 1:
        raise SpecError(f"'{ref}' 열이 여러 개예요: " + ", ".join(c["label"] for _, c in by_name))
    close = [c["label"] for c in cols if target and target in norm(c["label"])][:5]
    hint = f" 비슷한 열: {', '.join(close)}" if close else ""
    raise SpecError(f"'{ref}' 열을 찾지 못했어요.{hint}")


def short_label(table: dict[str, Any], col: ColumnRef) -> str:
    """Use the short header name in the output unless two columns share it."""
    same = sum(1 for c in table["columns"] if c["name"] == col.name)
    return col.name if same == 1 else col.label


def _to_number(v: Any) -> float | None:
    if is_number(v):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.replace(",", ""))
        except ValueError:
            return None
    return None


def make_predicate(table: dict[str, Any], flt: Filter) -> tuple[ColumnRef, Callable[[Any], bool]]:
    col = resolve_column(table, flt.column)
    wanted = {norm(v) for v in flt.values}
    nums = [n for n in (_to_number(v) for v in flt.values) if n is not None]
    op = flt.op

    def check(v: Any) -> bool:
        if op == "in":
            return norm(v) in wanted
        if op == "not_in":
            return norm(v) not in wanted
        if op == "eq":
            return norm(v) in wanted
        if op == "ne":
            return norm(v) not in wanted
        if op == "contains":
            return any(w in norm(v) for w in wanted)
        if op == "empty":
            return v is None or norm(v) == ""
        if op == "not_empty":
            return not (v is None or norm(v) == "")
        n = _to_number(v)
        if n is None or not nums:
            return False
        return {"gt": n > nums[0], "gte": n >= nums[0], "lt": n < nums[0], "lte": n <= nums[0]}[op]

    return col, check


def district_order(districts: list[str | None], known: list[str]) -> list[str | None]:
    """Districts in alias-dictionary order first, then the rest alphabetically, unknown last."""
    uniq = list(dict.fromkeys(districts))
    return sorted(uniq, key=lambda d: (d is None, known.index(d) if d in known else len(known), d or ""))


def _sort_key(v: Any) -> tuple:
    return (0, v, "") if is_number(v) else (1, 0, norm(v))


@dataclass
class FileReport:
    file_id: str
    file: str
    district: str | None
    rows: int = 0
    included: int = 0
    excluded: list[dict[str, Any]] = field(default_factory=list)  # {"reason", "count"}
    warning: str | None = None


def _select_rows(sheet: OutputSheet, files: list[SourceFile]):
    """Yield (file, table, included rows) after filters, and fill a FileReport per file."""
    reports, picked = [], []
    for f in files:
        table = find_table(f, sheet.source.sheet, sheet.source.table)
        rep = FileReport(f.id, f.name, f.district)
        reports.append(rep)
        if table is None:
            rep.warning = f"'{sheet.source.sheet}' 시트(표 {sheet.source.table + 1})가 없어요"
            continue
        preds = [(flt, *make_predicate(table, flt)) for flt in sheet.filters]
        rows = table["rows"]
        rep.rows = len(rows)
        reasons: Counter = Counter()
        kept = []
        for r in rows:
            failed = next(((flt, col) for flt, col, ok in preds if not ok(r["values"][col.position])), None)
            if failed is None:
                kept.append(r)
            else:
                flt, col = failed
                value = r["values"][col.position]
                reasons[f"{short_label(table, col)} = {norm(value) or '(빈 값)'}"] += 1
        rep.included = len(kept)
        rep.excluded = [{"reason": k, "count": v} for k, v in sorted(reasons.items(), key=lambda kv: -kv[1])]
        picked.append((f, table, kept))
    return reports, picked


def _round(v: float) -> float | int:
    v = round(v, 6)
    return int(v) if float(v).is_integer() else v


def run_aggregate(sheet: OutputSheet, files: list[SourceFile], known: list[str]) -> dict[str, Any]:
    reports, picked = _select_rows(sheet, files)
    if not sheet.measures:
        raise SpecError(f"'{sheet.title}': 합산할 열을 하나 이상 골라 주세요")
    header_table = next((t for _, t, _ in picked), None)
    if header_table is None:
        raise SpecError(f"'{sheet.title}': '{sheet.source.sheet}' 시트가 있는 파일이 없어요")

    group_labels = [short_label(header_table, resolve_column(header_table, g)) for g in sheet.group_by]
    measure_labels = []
    for m in sheet.measures:
        if m.agg == "count":
            measure_labels.append(m.label or "행 수")
        else:
            if not m.column:
                raise SpecError(f"'{sheet.title}': {m.agg} 계산에는 열이 필요해요")
            measure_labels.append(m.label or short_label(header_table, resolve_column(header_table, m.column)))

    acc: dict[tuple, list[list[float]]] = defaultdict(lambda: [[] for _ in sheet.measures])
    warnings: list[str] = []
    for f, table, rows in picked:
        gcols = [resolve_column(table, g) for g in sheet.group_by]
        mcols = [resolve_column(table, m.column) if m.agg != "count" else None for m in sheet.measures]
        for r in rows:
            key = (f.district, *[r["values"][c.position] for c in gcols])
            bucket = acc[key]
            for i, (m, col) in enumerate(zip(sheet.measures, mcols)):
                if m.agg == "count":
                    bucket[i].append(1)
                    continue
                v = r["values"][col.position]
                n = _to_number(v)
                if n is None and v not in (None, ""):
                    warnings.append(f"{f.name} {r['row']}행 '{col.name}' 값 '{v}'은 숫자가 아니라 뺐어요")
                bucket[i].append(n or 0.0)

    def finish(values: list[float], m: Measure) -> float | int | None:
        if not values:
            return 0
        if m.agg in ("sum", "count"):
            return _round(sum(values))
        if m.agg == "avg":
            return _round(sum(values) / len(values))
        return _round(min(values) if m.agg == "min" else max(values))

    order = district_order([k[0] for k in acc], known)
    rows_out = []
    for key in sorted(acc, key=lambda k: (order.index(k[0]), *[_sort_key(v) for v in k[1:]])):
        rows_out.append({"district": key[0], "groups": list(key[1:]),
                         "values": [finish(vals, m) for vals, m in zip(acc[key], sheet.measures)]})
    return {"title": sheet.title, "kind": "aggregate", "group_labels": group_labels,
            "measure_labels": measure_labels, "rows": rows_out, "files": [r.__dict__ for r in reports],
            "warnings": warnings[:50]}


def run_rows(sheet: OutputSheet, files: list[SourceFile], known: list[str]) -> dict[str, Any]:
    """'totals' collects each file's 합계 row; 'list' lists the filtered data rows."""
    if sheet.kind == "totals":
        reports, picked = [], []
        for f in files:
            table = find_table(f, sheet.source.sheet, sheet.source.table)
            rep = FileReport(f.id, f.name, f.district)
            reports.append(rep)
            if table is None:
                rep.warning = f"'{sheet.source.sheet}' 시트(표 {sheet.source.table + 1})가 없어요"
                continue
            if not table["totals"]:
                rep.warning = "합계 행이 없어요"
                continue
            rep.rows = rep.included = len(table["totals"])
            picked.append((f, table, table["totals"]))
    else:
        reports, picked = _select_rows(sheet, files)

    header_table = next((t for _, t, _ in picked), None)
    if header_table is None:
        raise SpecError(f"'{sheet.title}': 가져올 행이 있는 파일이 없어요")
    wanted = sheet.columns or [c["label"] for c in header_table["columns"]]

    order = district_order([f.district for f, _, _ in picked], known)
    picked.sort(key=lambda p: (order.index(p[0].district), p[0].name))
    out_rows = []
    # totals keep the full multi-row label: a short "내부" or "구조적" loses its meaning in a wide sheet
    labels = [(resolve_column(header_table, w).label if sheet.kind == "totals"
               else short_label(header_table, resolve_column(header_table, w))) for w in wanted]
    for f, table, rows in picked:
        cols = [resolve_column(table, w) for w in wanted]
        for r in rows:
            out_rows.append({"district": f.district, "file": f.name, "row": r["row"],
                             "values": [r["values"][c.position] for c in cols]})

    keep = list(range(len(labels)))
    if sheet.kind == "totals" and sheet.skip_empty_columns:
        keep = [i for i in keep if any(r["values"][i] not in (None, "") for r in out_rows)]
        # the column holding the "합계" word itself carries no number
        keep = [i for i in keep if not all(norm(r["values"][i]) in {"합계", "계", "총계"} for r in out_rows)]
    return {"title": sheet.title, "kind": sheet.kind, "labels": [labels[i] for i in keep],
            "numeric": [all(is_number(r["values"][i]) or r["values"][i] is None for r in out_rows) for i in keep],
            "rows": [{**r, "values": [r["values"][i] for i in keep]} for r in out_rows],
            "files": [r.__dict__ for r in reports], "warnings": []}


def run_job(job: Job, files: list[SourceFile], known_districts: list[str]) -> dict[str, Any]:
    results = []
    for sheet in job.sheets:
        scoped = [f for f in files if norm(f.category) == norm(sheet.source.category)]
        if not scoped:
            raise SpecError(f"'{sheet.title}': '{sheet.source.category}' 파일이 없어요")
        runner = run_aggregate if sheet.kind == "aggregate" else run_rows
        results.append(runner(sheet, scoped, known_districts))
    return {"name": job.name, "sheets": results}
