"""근거 추적: which source rows went into one number of an aggregate sheet.

The rows are found by running the same selection the aggregate used (filters, aliases), so the list always
matches the number on screen: a cell (one 분구 + 묶음 row), a 분구 소계 or the 합계.
"""
from __future__ import annotations

from typing import Any, Literal

from .aliases import EMPTY, AliasBook, norm
from .run import (SourceFile, SpecError, _round, _select_rows, _to_number, is_number, resolve_column,
                  sheet_index, short_label, Names)
from .spec import Job

Scope = Literal["row", "district", "total"]


def _same(a: Any, b: Any) -> bool:
    if is_number(a) and is_number(b):
        return float(a) == float(b)
    return norm(a) == norm(b)


def drill(job: Job, files: list[SourceFile], sheet_index_in_job: int, measure_index: int, scope: Scope = "row",
          district: str | None = None, groups: list[Any] | None = None, book: AliasBook = EMPTY) -> dict[str, Any]:
    if not 0 <= sheet_index_in_job < len(job.sheets):
        raise SpecError("결과 시트를 찾지 못했어요")
    sheet = job.sheets[sheet_index_in_job]
    if sheet.kind != "aggregate":
        raise SpecError("근거 추적은 집계 시트에서만 해요. 목록·총계 시트는 행마다 원본 위치가 있어요")
    if not 0 <= measure_index < len(sheet.measures):
        raise SpecError("합산 열을 찾지 못했어요")
    measure = sheet.measures[measure_index]
    names = Names.of(sheet, book)
    scoped = [f for f in files if norm(f.category) == norm(sheet.source.category)]
    _, picked = _select_rows(sheet, scoped, names)
    if not picked:
        raise SpecError(f"'{sheet.source.sheet}' 시트가 있는 파일이 없어요")

    header = picked[0][1]
    col = lambda table, ref: resolve_column(table, ref, names.columns(ref))  # noqa: E731
    group_labels = [short_label(header, col(header, g)) for g in sheet.group_by]
    if measure.agg == "count":
        measure_label, column_label = measure.label or "행 수", None
    else:
        mc = col(header, measure.column)
        measure_label, column_label = measure.label or short_label(header, mc), short_label(header, mc)
    filter_labels = [short_label(header, col(header, f.column)) for f in sheet.filters]

    rows_out, values = [], []
    for f, table, rows in picked:
        if scope != "total" and f.district != district:
            continue
        gcols = [col(table, g) for g in sheet.group_by]
        fcols = [col(table, flt.column) for flt in sheet.filters]
        vcol = col(table, measure.column) if measure.agg != "count" else None
        where = sheet_index(f, sheet.source.sheet, names.sheets())
        sheet_name = f.parsed["sheets"][where]["name"] if where is not None else sheet.source.sheet
        for r in rows:
            gvals = [r["values"][c.position] for c in gcols]
            if scope == "row" and (groups is None or len(groups) != len(gvals)
                                   or not all(_same(a, b) for a, b in zip(gvals, groups))):
                continue
            raw = 1 if vcol is None else r["values"][vcol.position]
            n = 1.0 if vcol is None else _to_number(raw)
            values.append(n or 0.0)
            rows_out.append({"file_id": f.id, "file": f.name, "district": f.district, "sheet": sheet_name,
                             "sheet_index": where, "row": r["row"], "groups": gvals,
                             "filters": [r["values"][c.position] for c in fcols], "value": raw,
                             "counted": n is not None})

    if not values:
        result = 0
    elif measure.agg in ("sum", "count"):
        result = _round(sum(values))
    elif measure.agg == "avg":
        result = _round(sum(values) / len(values))
    else:
        result = _round(min(values) if measure.agg == "min" else max(values))
    return {"title": sheet.title, "measure_label": measure_label, "column_label": column_label,
            "agg": measure.agg, "scope": scope, "district": district, "groups": groups,
            "group_labels": group_labels, "filter_labels": filter_labels,
            "result": result, "rows": rows_out}
