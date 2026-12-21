"""Write a job result to an .xlsx file: one sheet per output, subtotals and totals as SUM formulas."""
from __future__ import annotations

import io
import re
from typing import Any

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .run import RATIO_RE
from .spec import Job, OutputSheet

THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD = PatternFill("solid", fgColor="DDEBF7")
SUB = PatternFill("solid", fgColor="F2F2F2")
TOTAL = PatternFill("solid", fgColor="FFF2CC")
OP_TEXT = {"in": "∈", "not_in": "∉", "eq": "=", "ne": "≠", "contains": "포함", "gt": ">", "gte": "≥",
           "lt": "<", "lte": "≤", "empty": "비어 있음", "not_empty": "값 있음"}
INVALID_SHEET_CHARS = re.compile(r"[\[\]\*\?/\\:]")


def describe(sheet: OutputSheet) -> str:
    src = f"{sheet.source.category} · {sheet.source.sheet}"
    if sheet.kind == "totals":
        return f"원본: {src} · 각 파일의 합계 행"
    conds = []
    for f in sheet.filters:
        vals = ", ".join(str(v) for v in f.values)
        conds.append(f"{f.column} {OP_TEXT[f.op]} {{{vals}}}" if f.values else f"{f.column} {OP_TEXT[f.op]}")
    return f"원본: {src}" + (f" · 조건: {' 그리고 '.join(conds)}" if conds else " · 조건 없음")


def _style_row(ws, row: int, ncols: int, fill=None, bold=False) -> None:
    for c in range(1, ncols + 1):
        cell = ws.cell(row, c)
        cell.border = BORDER
        if fill:
            cell.fill = fill
        if bold:
            cell.font = Font(bold=True)


def _header(ws, row: int, labels: list[str]) -> None:
    for j, label in enumerate(labels, 1):
        cell = ws.cell(row, j, label)
        cell.font, cell.fill, cell.border = Font(bold=True), HEAD, BORDER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[row].height = 36 if max((len(str(l)) for l in labels), default=0) > 10 else 22


def _write(ws, row: int, values: list[Any]) -> None:
    for j, v in enumerate(values, 1):
        cell = ws.cell(row, j, v)
        cell.border = BORDER
        if isinstance(v, float):
            cell.number_format = "#,##0.0##"


def _widths(ws, labels: list[str], min_width: int = 8) -> None:
    for j, label in enumerate(labels, 1):
        longest = len(str(label))
        for cells in ws.iter_rows(min_row=5, min_col=j, max_col=j):
            v = cells[0].value
            if v is not None and not str(v).startswith("="):
                longest = max(longest, len(str(v)))
        ws.column_dimensions[get_column_letter(j)].width = min(max(min_width, longest * 1.5), 45)


def _aggregate(ws, sheet: OutputSheet, res: dict[str, Any]) -> None:
    labels = ["분구", *res["group_labels"], *res["measure_labels"]]
    first_measure = 2 + len(res["group_labels"])
    _header(ws, 4, labels)
    r = 5
    subtotal_rows = []
    districts = list(dict.fromkeys(row["district"] for row in res["rows"]))
    for d in districts:
        start = r
        for row in (x for x in res["rows"] if x["district"] == d):
            _write(ws, r, [d or "(분구 없음)", *row["groups"], *row["values"]])
            r += 1
        if res["group_labels"]:
            ws.cell(r, 1, f"{d or '(분구 없음)'} 소계")
            for j in range(first_measure, len(labels) + 1):
                col = get_column_letter(j)
                ws.cell(r, j, f"=SUM({col}{start}:{col}{r - 1})")
            _style_row(ws, r, len(labels), SUB, bold=True)
            subtotal_rows.append(r)
            r += 1
    ws.cell(r, 1, "합계")
    for j in range(first_measure, len(labels) + 1):
        col = get_column_letter(j)
        if subtotal_rows:
            ws.cell(r, j, "=" + "+".join(f"{col}{s}" for s in subtotal_rows))
        else:
            ws.cell(r, j, f"=SUM({col}5:{col}{r - 1})")
    _style_row(ws, r, len(labels), TOTAL, bold=True)
    _widths(ws, labels)
    ws.freeze_panes = ws.cell(5, first_measure)
    if res.get("chart") and res["rows"]:
        _chart(ws, res, first_col=len(labels) + 2)


def _row_name(row: dict[str, Any]) -> str:
    return " ".join(str(v) for v in [row["district"] or "(분구 없음)", *row["groups"]] if v not in (None, ""))


def _chart(ws, res: dict[str, Any], first_col: int) -> None:
    """A small data block right of the table (values, not formulas, so every viewer draws it) and its chart."""
    series = res["chart"]["measures"]
    labels = ["항목", *[res["measure_labels"][i] for i in series]]
    for j, label in enumerate(labels):
        cell = ws.cell(4, first_col + j, label)
        cell.font, cell.fill, cell.border = Font(bold=True), HEAD, BORDER
    for i, row in enumerate(res["rows"], start=5):
        ws.cell(i, first_col, _row_name(row)).border = BORDER
        for j, m in enumerate(series, start=1):
            ws.cell(i, first_col + j, row["values"][m]).border = BORDER
    last = 4 + len(res["rows"])
    ws.cell(3, first_col, "차트 데이터").font = Font(color="595959")
    ws.column_dimensions[get_column_letter(first_col)].width = max(10, max(len(_row_name(r)) for r in res["rows"]) * 1.6)

    chart = BarChart() if res["chart"]["type"] == "bar" else LineChart()
    if isinstance(chart, BarChart):
        chart.type, chart.grouping = "col", "clustered"
    chart.title = res["title"]
    chart.height, chart.width = 9, max(16, 1.6 * len(res["rows"]) * max(1, len(series)) ** 0.5)
    data = Reference(ws, min_col=first_col + 1, max_col=first_col + len(series), min_row=4, max_row=last)
    cats = Reference(ws, min_col=first_col, min_row=5, max_row=last)
    chart.add_data(data, titles_from_data=True)
    chart.set_categories(cats)
    chart.legend.position = "b"
    if len(series) == 1:
        chart.legend = None
    ws.add_chart(chart, ws.cell(last + 3, first_col).coordinate)


def _rows(ws, sheet: OutputSheet, res: dict[str, Any]) -> None:
    extra = ["원본 위치"] if sheet.kind == "list" else []
    labels = ["분구", *res["labels"], *extra]
    _header(ws, 4, labels)
    r = 5
    for row in res["rows"]:
        tail = [f"{row['file']} / {sheet.source.sheet} / {row['row']}행"] if extra else []
        _write(ws, r, [row["district"] or "(분구 없음)", *row["values"], *tail])
        r += 1
    if sheet.kind == "totals" and res["rows"]:
        ws.cell(r, 1, "합계")
        for j, (label, numeric) in enumerate(zip(res["labels"], res["numeric"]), start=2):
            if numeric and not RATIO_RE.search(label):
                col = get_column_letter(j)
                ws.cell(r, j, f"=SUM({col}5:{col}{r - 1})")
        _style_row(ws, r, len(labels), TOTAL, bold=True)
    _widths(ws, labels, min_width=10)
    ws.freeze_panes = ws.cell(5, 2)


def _sheet_name(title: str, used: set[str]) -> str:
    base = INVALID_SHEET_CHARS.sub("_", title).strip()[:31] or "Sheet"
    name, n = base, 2
    while name in used:
        suffix = f" ({n})"
        name, n = base[: 31 - len(suffix)] + suffix, n + 1
    used.add(name)
    return name


def export_job(job: Job, result: dict[str, Any]) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    used: set[str] = set()
    for sheet, res in zip(job.sheets, result["sheets"]):
        ws = wb.create_sheet(_sheet_name(sheet.title, used))
        ws["A1"] = sheet.title
        ws["A1"].font = Font(bold=True, size=13)
        ws["A2"] = describe(sheet)
        ws["A2"].font = Font(color="595959")
        (_aggregate if sheet.kind == "aggregate" else _rows)(ws, sheet, res)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
