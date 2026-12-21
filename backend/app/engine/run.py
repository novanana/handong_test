"""Run a 조회 명세 over the parsed files of an upload batch.

Numbers are computed here, in code. The result keeps, per file, how many rows were included and why
the others were left out, and a list of 검산 checks, so the screen can show both next to the numbers.
Names in the job are looked up as written first, then through the 별칭 사전 (AliasBook).
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable

from .aliases import EMPTY, AliasBook, norm
from .spec import Filter, Job, Measure, OutputSheet


class SpecError(ValueError):
    """The 명세 refers to something that is not in the files (shown to the user as is)."""


RATIO_RE = re.compile(r"%|률|율|비율|평균")  # columns whose rows don't add up to a total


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


@dataclass
class Names:
    """Alias lookups for one output sheet's source."""
    book: AliasBook
    category: str
    sheet: str

    @classmethod
    def of(cls, sheet: OutputSheet, book: AliasBook) -> "Names":
        return cls(book, sheet.source.category, sheet.source.sheet)

    def sheets(self) -> list[str]:
        return self.book.sheet_aliases(self.category, self.sheet)

    def columns(self, ref: str) -> list[str]:
        return self.book.column_aliases(self.category, self.sheet, ref)

    def values(self, column: str, value: Any) -> list[str]:
        return self.book.value_aliases(self.category, self.sheet, column, value)


def find_sheet(f: SourceFile, sheet: str, aliases: list[str] = ()) -> dict[str, Any] | None:
    for name in [sheet, *aliases]:
        s = next((s for s in f.parsed["sheets"] if norm(s["name"]) == norm(name)), None)
        if s is not None:
            return s
    return None


def sheet_index(f: SourceFile, sheet: str, aliases: list[str] = ()) -> int | None:
    """Position of the sheet in the file, for links from a result back to the sheet view."""
    found = find_sheet(f, sheet, aliases)
    return next((i for i, s in enumerate(f.parsed["sheets"]) if s is found), None)


def find_table(f: SourceFile, sheet: str, table: int, aliases: list[str] = ()) -> dict[str, Any] | None:
    s = find_sheet(f, sheet, aliases)
    if s is None or table >= len(s["tables"]):
        return None
    return s["tables"][table]


def _match_column(table: dict[str, Any], ref: str) -> ColumnRef | None:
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
    return None


def resolve_column(table: dict[str, Any], ref: str, aliases: list[str] = ()) -> ColumnRef:
    """Find a column by its full label, then by its unambiguous short name, then through its aliases."""
    for name in [ref, *aliases]:
        found = _match_column(table, name)
        if found is not None:
            return found
    target = norm(ref)
    close = [c["label"] for c in table["columns"] if target and target in norm(c["label"])][:5]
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


def make_predicate(table: dict[str, Any], flt: Filter,
                   names: Names | None = None) -> tuple[ColumnRef, Callable[[Any], bool]]:
    col = resolve_column(table, flt.column, names.columns(flt.column) if names else ())
    wanted = {norm(v) for v in flt.values}
    if names:
        wanted |= {norm(a) for v in flt.values for a in names.values(flt.column, v)}
    nums = [n for n in (_to_number(v) for v in flt.values) if n is not None]
    op = flt.op

    def check(v: Any) -> bool:
        if op in ("in", "eq"):
            return norm(v) in wanted
        if op in ("not_in", "ne"):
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


def _round(v: float) -> float | int:
    v = round(v, 6)
    return int(v) if float(v).is_integer() else v


@dataclass
class FileReport:
    file_id: str
    file: str
    district: str | None
    rows: int = 0
    included: int = 0
    excluded: list[dict[str, Any]] = field(default_factory=list)  # {"reason", "count"}
    warning: str | None = None


# ---------------------------------------------------------------- 검산


def _check(level: str, message: str) -> dict[str, str]:
    return {"level": level, "message": message}  # level: error | warn | info | ok


def check_totals_row(f: SourceFile, table: dict[str, Any], cols: list[ColumnRef]) -> list[dict[str, str]]:
    """Every data row of the source must add up to the source's own 합계 row (catches rows the parser missed)."""
    if not table["totals"]:
        return [_check("info", f"{f.name}: 원본에 합계 행이 없어 합계 대조는 건너뛰었어요")]
    total = table["totals"][0]["values"]
    matched, out = 0, []
    for col in cols:
        expected = total[col.position]
        if not is_number(expected) or RATIO_RE.search(col.label):
            continue
        values = [_to_number(r["values"][col.position]) for r in table["rows"]]
        if not any(v is not None for v in values):
            continue
        got = sum(v or 0.0 for v in values)
        if abs(got - expected) > max(1e-6 * abs(expected), 0.0005):
            out.append(_check("warn", f"{f.name}: '{col.name}' 데이터 행의 합 {_round(got)}이 원본 합계 행 "
                                      f"{_round(expected)}과 달라요"))
        else:
            matched += 1
    if matched:
        out.insert(0, _check("ok", f"{f.name}: 원본 합계 행과 {matched}개 열이 일치해요"))
    return out


def check_error_cells(f: SourceFile, sheet_name: str, aliases: list[str], table: dict[str, Any],
                      rows: list[dict[str, Any]], cols: list[ColumnRef]) -> list[dict[str, str]]:
    sheet = find_sheet(f, sheet_name, aliases)
    used_rows = {r["row"] for r in rows}
    used_cols = {table["first_col"] + c.position for c in cols}
    bad = [e for e in (sheet or {}).get("errors", []) if e["row"] in used_rows and e["col"] in used_cols]
    return [_check("warn", f"{f.name}: 쓰인 셀 {len(bad)}개에 오류값이 있어요 "
                           f"({', '.join(f'{e['row']}행 {e['value']}' for e in bad[:3])})")] if bad else []


def summarize(checks: list[dict[str, str]]) -> str:
    levels = {c["level"] for c in checks}
    return "error" if "error" in levels else "warn" if "warn" in levels else "ok"


# ---------------------------------------------------------------- runners


def _select_rows(sheet: OutputSheet, files: list[SourceFile], names: Names):
    """Apply the filters per file; returns FileReports and (file, table, included rows)."""
    reports, picked = [], []
    for f in files:
        table = find_table(f, sheet.source.sheet, sheet.source.table, names.sheets())
        rep = FileReport(f.id, f.name, f.district)
        reports.append(rep)
        if table is None:
            rep.warning = f"'{sheet.source.sheet}' 시트(표 {sheet.source.table + 1})가 없어요"
            continue
        preds = [(flt, *make_predicate(table, flt, names)) for flt in sheet.filters]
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


def _missing_sheet_checks(reports: list[FileReport]) -> list[dict[str, str]]:
    return [_check("error", f"{r.file}: {r.warning}") for r in reports if r.warning]


def run_aggregate(sheet: OutputSheet, files: list[SourceFile], known: list[str], book: AliasBook) -> dict[str, Any]:
    names = Names.of(sheet, book)
    col = lambda table, ref: resolve_column(table, ref, names.columns(ref))  # noqa: E731
    reports, picked = _select_rows(sheet, files, names)
    if not sheet.measures:
        raise SpecError(f"'{sheet.title}': 합산할 열을 하나 이상 골라 주세요")
    header_table = next((t for _, t, _ in picked), None)
    if header_table is None:
        raise SpecError(f"'{sheet.title}': '{sheet.source.sheet}' 시트가 있는 파일이 없어요")

    group_labels = [short_label(header_table, col(header_table, g)) for g in sheet.group_by]
    measure_labels = []
    for m in sheet.measures:
        if m.agg == "count":
            measure_labels.append(m.label or "행 수")
        else:
            if not m.column:
                raise SpecError(f"'{sheet.title}': {m.agg} 계산에는 열이 필요해요")
            measure_labels.append(m.label or short_label(header_table, col(header_table, m.column)))

    acc: dict[tuple, list[list[float]]] = defaultdict(lambda: [[] for _ in sheet.measures])
    warnings: list[str] = []
    checks = _missing_sheet_checks(reports)
    for f, table, rows in picked:
        gcols = [col(table, g) for g in sheet.group_by]
        mcols = [col(table, m.column) if m.agg != "count" else None for m in sheet.measures]
        for r in rows:
            key = (f.district, *[r["values"][c.position] for c in gcols])
            bucket = acc[key]
            for i, (m, mc) in enumerate(zip(sheet.measures, mcols)):
                if m.agg == "count":
                    bucket[i].append(1)
                    continue
                v = r["values"][mc.position]
                n = _to_number(v)
                if n is None and v not in (None, ""):
                    warnings.append(f"{f.name} {r['row']}행 '{mc.name}' 값 '{v}'은 숫자가 아니라 뺐어요")
                bucket[i].append(n or 0.0)
        summed = [mc for m, mc in zip(sheet.measures, mcols) if mc is not None and m.agg == "sum"]
        checks += check_totals_row(f, table, summed)
        checks += check_error_cells(f, sheet.source.sheet, names.sheets(), table, rows, [*gcols, *summed])
    if warnings:
        checks.append(_check("warn", f"숫자가 아닌 값 {len(warnings)}개를 합산에서 뺐어요"))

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
    chart = None
    if sheet.chart is not None:
        series = [i for i in sheet.chart.measures if 0 <= i < len(sheet.measures)] or [0]
        chart = {"type": sheet.chart.type, "measures": list(dict.fromkeys(series))}
    return {"title": sheet.title, "kind": "aggregate", "group_labels": group_labels,
            "measure_labels": measure_labels, "rows": rows_out, "files": [r.__dict__ for r in reports],
            "warnings": warnings[:50], "checks": checks, "check_status": summarize(checks), "chart": chart}


def run_rows(sheet: OutputSheet, files: list[SourceFile], known: list[str], book: AliasBook) -> dict[str, Any]:
    """'totals' collects each file's 합계 row; 'list' lists the filtered data rows."""
    names = Names.of(sheet, book)
    col = lambda table, ref: resolve_column(table, ref, names.columns(ref))  # noqa: E731
    if sheet.kind == "totals":
        reports, picked = [], []
        for f in files:
            table = find_table(f, sheet.source.sheet, sheet.source.table, names.sheets())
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
        reports, picked = _select_rows(sheet, files, names)

    header_table = next((t for _, t, _ in picked), None)
    if header_table is None:
        raise SpecError(f"'{sheet.title}': 가져올 행이 있는 파일이 없어요")
    wanted = sheet.columns or [c["label"] for c in header_table["columns"]]

    order = district_order([f.district for f, _, _ in picked], known)
    picked.sort(key=lambda p: (order.index(p[0].district), p[0].name))
    out_rows = []
    checks = _missing_sheet_checks(reports)
    # totals keep the full multi-row label: a short "내부" or "구조적" loses its meaning in a wide sheet
    labels = [(col(header_table, w).label if sheet.kind == "totals"
               else short_label(header_table, col(header_table, w))) for w in wanted]
    for f, table, rows in picked:
        cols = [col(table, w) for w in wanted]
        where = sheet_index(f, sheet.source.sheet, names.sheets())
        for r in rows:
            out_rows.append({"district": f.district, "file": f.name, "file_id": f.id, "sheet_index": where,
                             "row": r["row"], "values": [r["values"][c.position] for c in cols]})
        checks += check_totals_row(f, table, cols)
        checks += check_error_cells(f, sheet.source.sheet, names.sheets(), table, rows, cols)

    keep = list(range(len(labels)))
    if sheet.kind == "totals" and sheet.skip_empty_columns:
        keep = [i for i in keep if any(r["values"][i] not in (None, "") for r in out_rows)]
        # the column holding the "합계" word itself carries no number
        keep = [i for i in keep if not all(norm(r["values"][i]) in {"합계", "계", "총계"} for r in out_rows)]
    return {"title": sheet.title, "kind": sheet.kind, "labels": [labels[i] for i in keep],
            "numeric": [all(is_number(r["values"][i]) or r["values"][i] is None for r in out_rows) for i in keep],
            "rows": [{**r, "values": [r["values"][i] for i in keep]} for r in out_rows],
            "files": [r.__dict__ for r in reports], "warnings": [],
            "checks": checks, "check_status": summarize(checks)}


def run_job(job: Job, files: list[SourceFile], known_districts: list[str], book: AliasBook = EMPTY) -> dict[str, Any]:
    results = []
    for sheet in job.sheets:
        scoped = [f for f in files if norm(f.category) == norm(sheet.source.category)]
        if not scoped:
            raise SpecError(f"'{sheet.title}': '{sheet.source.category}' 파일이 없어요")
        runner = run_aggregate if sheet.kind == "aggregate" else run_rows
        results.append(runner(sheet, scoped, known_districts, book))
    statuses = [r["check_status"] for r in results]
    overall = "error" if "error" in statuses else "warn" if "warn" in statuses else "ok"
    return {"name": job.name, "sheets": results, "check_status": overall}
