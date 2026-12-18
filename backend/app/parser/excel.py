"""Read spreadsheet files and find the tables inside each sheet.

A sheet is turned into a grid of values, then split into tables. For every table the parser reports
the header rows (joined into one label per column), the data rows, the total rows (합계/계 ...) and
the rows it left out together with the reason, so the user can check how the sheet was understood.
"""
from __future__ import annotations

import csv
import datetime as dt
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from openpyxl.utils import get_column_letter

SUPPORTED_EXTENSIONS = {".xlsx", ".xlsm", ".xls", ".csv"}
TOTAL_WORDS = {"합계", "계", "총계", "소계", "누계", "총합계", "합", "total", "sum", "subtotal", "grandtotal"}
ERROR_VALUES = {"#REF!", "#N/A", "#VALUE!", "#DIV/0!", "#NAME?", "#NUM!", "#NULL!"}
NUMERIC_ROW_RATIO = 0.3  # a row with at least this share of numbers is a data row
MAX_HEADER_GAP = 1  # empty rows allowed between header rows
MAX_ROWS = 50_000

ROW_KINDS = ("title", "meta", "header", "data", "total", "excluded", "note")


@dataclass
class SheetGrid:
    name: str
    state: str  # visible | hidden | veryHidden
    values: list[list[Any]]  # row-major, 0-based
    merged: list[tuple[int, int, int, int]]  # (min_row, min_col, max_row, max_col), 1-based


@dataclass
class Column:
    index: int  # 1-based column number in the sheet
    letter: str
    label: str  # header rows joined, e.g. "구조적결함 균열 수평 대"
    name: str  # last header part, e.g. "대"


@dataclass
class TableRow:
    row: int  # 1-based sheet row
    values: list[Any]  # one value per table column


@dataclass
class ExcludedRow:
    row: int
    reason: str
    values: list[Any]


@dataclass
class Table:
    index: int
    title: str | None
    meta: dict[str, Any]
    header_rows: list[int]
    first_col: int
    last_col: int
    columns: list[Column]
    rows: list[TableRow] = field(default_factory=list)
    totals: list[TableRow] = field(default_factory=list)
    excluded: list[ExcludedRow] = field(default_factory=list)


@dataclass
class SheetResult:
    name: str
    state: str
    max_row: int
    max_col: int
    tables: list[Table]
    row_kinds: dict[int, dict[str, Any]]  # row -> {"kind", "table", "reason"?}
    merged: list[tuple[int, int, int, int]]
    errors: list[dict[str, Any]]  # cells holding #REF! and friends


@dataclass
class WorkbookResult:
    file_name: str
    sheets: list[SheetResult]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------- loading


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        value = value.strip()
        return value or None
    if isinstance(value, bool):
        return value
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return int(value)
    return value


def _trim(values: list[list[Any]]) -> list[list[Any]]:
    """Drop trailing empty rows and columns (sheets often report a used range larger than the data)."""
    while values and all(v is None for v in values[-1]):
        values.pop()
    width = max((max((i + 1 for i, v in enumerate(r) if v is not None), default=0) for r in values), default=0)
    return [r[:width] + [None] * (width - len(r[:width])) for r in values]


def load_xlsx(path: Path) -> list[SheetGrid]:
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True, keep_vba=False)
    grids = []
    for ws in wb.worksheets:
        rows = []
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i >= MAX_ROWS:
                break
            rows.append([_clean(v) for v in row])
        merged = [(r.min_row, r.min_col, r.max_row, r.max_col) for r in ws.merged_cells.ranges]
        grids.append(SheetGrid(ws.title, ws.sheet_state, _trim(rows), merged))
    wb.close()
    return grids


def load_xls(path: Path) -> list[SheetGrid]:
    import xlrd

    book = xlrd.open_workbook(str(path), formatting_info=True)
    grids = []
    for sh in book.sheets():
        rows = []
        for r in range(min(sh.nrows, MAX_ROWS)):
            row = []
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    row.append(_clean(xlrd.xldate.xldate_as_datetime(cell.value, book.datemode)))
                elif cell.ctype == xlrd.XL_CELL_ERROR:
                    row.append(xlrd.error_text_from_code.get(cell.value, "#ERR"))
                else:
                    row.append(_clean(cell.value))
            rows.append(row)
        merged = [(rlo + 1, clo + 1, rhi, chi) for rlo, rhi, clo, chi in sh.merged_cells]
        state = "hidden" if sh.visibility else "visible"
        grids.append(SheetGrid(sh.name, state, _trim(rows), merged))
    return grids


_NUMBER_RE = re.compile(r"^-?[\d,]+(\.\d+)?$")


def _csv_value(text: str) -> Any:
    text = text.strip()
    if text and _NUMBER_RE.match(text):
        num = float(text.replace(",", ""))
        return int(num) if num.is_integer() else num
    return text or None


def load_csv(path: Path) -> list[SheetGrid]:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp949", "euc-kr", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    rows = [[_csv_value(v) for v in row] for row in csv.reader(text.splitlines())][:MAX_ROWS]
    return [SheetGrid(path.stem, "visible", _trim(rows), [])]


def load_grids(path: Path) -> list[SheetGrid]:
    ext = path.suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        return load_xlsx(path)
    if ext == ".xls":
        return load_xls(path)
    if ext == ".csv":
        return load_csv(path)
    raise ValueError(f"지원하지 않는 형식: {ext}")


# ---------------------------------------------------------------- analysis


def is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def norm_text(v: Any) -> str:
    return re.sub(r"\s+", "", str(v)) if v is not None else ""


@dataclass
class _RowInfo:
    nonempty: int
    numbers: int
    first_text: str | None

    @property
    def empty(self) -> bool:
        return self.nonempty == 0

    @property
    def is_total(self) -> bool:
        return self.first_text is not None and norm_text(self.first_text).lower() in TOTAL_WORDS and self.numbers > 0

    @property
    def is_numeric(self) -> bool:
        return self.nonempty > 0 and self.numbers / self.nonempty >= NUMERIC_ROW_RATIO

    @property
    def is_text(self) -> bool:
        return self.nonempty > 0 and not self.is_numeric and not self.is_total


def _row_info(row: list[Any]) -> _RowInfo:
    nonempty = numbers = 0
    first_text = None
    for v in row:
        if v is None:
            continue
        nonempty += 1
        if is_number(v):
            numbers += 1
        elif first_text is None and isinstance(v, str) and v not in ERROR_VALUES:
            first_text = v
    return _RowInfo(nonempty, numbers, first_text)


class _MergeMap:
    """Answer "which merged range covers this cell" for header label building."""

    def __init__(self, merged: list[tuple[int, int, int, int]]):
        self.anchor: dict[tuple[int, int], tuple[int, int]] = {}
        for r1, c1, r2, c2 in merged:
            if (r2 - r1 + 1) * (c2 - c1 + 1) > 20_000:
                continue  # absurd ranges (whole rows/columns) carry no header meaning
            for r in range(r1, r2 + 1):
                for c in range(c1, c2 + 1):
                    self.anchor[(r, c)] = (r1, c1)

    def value(self, values: list[list[Any]], r: int, c: int) -> Any:
        ar, ac = self.anchor.get((r, c), (r, c))
        row = values[ar - 1] if ar - 1 < len(values) else []
        return row[ac - 1] if ac - 1 < len(row) else None


def _cell(values: list[list[Any]], r: int, c: int) -> Any:
    row = values[r - 1]
    return row[c - 1] if c - 1 < len(row) else None


def _build_columns(values, merges: _MergeMap, header_rows: list[int], first_col: int, last_col: int) -> list[Column]:
    columns, seen = [], {}
    for c in range(first_col, last_col + 1):
        parts: list[str] = []
        for r in header_rows:
            v = merges.value(values, r, c)
            if v is None or is_number(v):
                continue  # weight numbers (80, 100 ...) sitting in header rows are not part of a label
            text = norm_text(v)
            if not text or text.lower() == "x" or (parts and parts[-1] == text):
                continue
            parts.append(text)
        letter = get_column_letter(c)
        label = " ".join(parts) if parts else f"열 {letter}"
        if label in seen:
            seen[label] += 1
            label = f"{label} ({seen[label]})"
        else:
            seen[label] = 1
        columns.append(Column(c, letter, label, parts[-1] if parts else f"열 {letter}"))
    return columns


def _split_title_meta(values, header_rows: list[int], info: list[_RowInfo]):
    """Leading header rows with one or two cells are a title or "key : value" meta, not column headers."""
    title, meta, consumed = None, {}, []
    for r in header_rows:
        if info[r - 1].nonempty > 2:
            break
        cells = [v for v in values[r - 1] if v is not None]
        consumed.append(r)
        if len(cells) == 2 or (len(cells) == 1 and ":" in str(cells[0])):
            key = norm_text(str(cells[0]).split(":")[0])
            meta[key] = cells[1] if len(cells) == 2 else str(cells[0]).split(":", 1)[1].strip()
        elif title is None:
            title = norm_text(cells[0]) if cells else None
    return title, meta, consumed


def analyze_grid(grid: SheetGrid) -> SheetResult:
    values = grid.values
    n = len(values)
    info = [_row_info(r) for r in values]
    merges = _MergeMap(grid.merged)
    tables: list[Table] = []
    row_kinds: dict[int, dict[str, Any]] = {}

    def next_nonempty(i: int) -> int | None:
        while i < n and info[i].empty:
            i += 1
        return i if i < n else None

    i = 0
    while i < n:
        if info[i].empty:
            i += 1
            continue

        # 1) header block: consecutive text rows, allowing short empty gaps
        header: list[int] = []
        j = i
        while j < n and info[j].is_text:
            header.append(j + 1)
            j += 1
            nxt = next_nonempty(j)
            if nxt is not None and nxt - j <= MAX_HEADER_GAP and info[nxt].is_text:
                j = nxt
        data_start = next_nonempty(j)
        if header and (data_start is None or data_start - j > MAX_HEADER_GAP or info[data_start].is_text):
            for r in header:  # text with no numbers under it: notes, descriptions
                row_kinds[r] = {"kind": "note", "table": None}
            i = j
            continue
        if data_start is None:
            break

        # 2) data block: numeric and total rows; empty runs are fine until a new text block starts
        block: list[int] = []
        k = data_start
        while k < n:
            if info[k].empty:
                nxt = next_nonempty(k)
                if nxt is None or info[nxt].is_text:
                    break
                k = nxt
                continue
            if info[k].is_text:
                break
            block.append(k + 1)
            k += 1

        title, meta, consumed = _split_title_meta(values, header, info)
        col_rows = [r for r in header if r not in consumed]
        used_cols = [c + 1 for r in col_rows + block for c, v in enumerate(values[r - 1]) if v is not None]
        first_col, last_col = (min(used_cols), max(used_cols)) if used_cols else (1, 1)
        columns = _build_columns(values, merges, col_rows, first_col, last_col)
        t = Table(len(tables), title, meta, col_rows, first_col, last_col, columns)

        def row_values(r: int) -> list[Any]:
            return [_cell(values, r, c) for c in range(first_col, last_col + 1)]

        # label column: the leftmost column where any data row holds text (merged label cells count)
        def has_text(r: int, c: int) -> bool:
            ar, _ = merges.anchor.get((r, c), (r, c))
            if ar != r and info[ar - 1].is_total:
                return False  # a cell merged into a 합계 label belongs to the total, not to this row
            v = merges.value(values, r, c)
            return isinstance(v, str) and v not in ERROR_VALUES

        plain = [r for r in block if not info[r - 1].is_total]
        label_col = next((c for c in range(first_col, last_col + 1) if any(has_text(r, c) for r in plain)), None)
        seen_labeled = False
        for r in block:
            ri = info[r - 1]
            if ri.is_total:
                t.totals.append(TableRow(r, row_values(r)))
                row_kinds[r] = {"kind": "total", "table": t.index}
                continue
            labeled = label_col is None or has_text(r, label_col)
            if labeled:
                seen_labeled = True
                t.rows.append(TableRow(r, row_values(r)))
                row_kinds[r] = {"kind": "data", "table": t.index}
            else:
                reason = "가중치 행 (라벨 없이 머리글 바로 아래)" if not seen_labeled else "보조 계산 행 (라벨 없음)"
                if t.totals:
                    reason = "합계 아래 보조 행 (라벨 없음)"
                t.excluded.append(ExcludedRow(r, reason, row_values(r)))
                row_kinds[r] = {"kind": "excluded", "table": t.index, "reason": reason}
        for r in consumed:
            row_kinds[r] = {"kind": "meta" if info[r - 1].nonempty == 2 or ":" in str(info[r - 1].first_text) else "title",
                            "table": t.index}
        for r in col_rows:
            row_kinds[r] = {"kind": "header", "table": t.index}
        tables.append(t)
        i = k

    errors = [{"row": r + 1, "col": c + 1, "value": v}
              for r, row in enumerate(values) for c, v in enumerate(row) if isinstance(v, str) and v in ERROR_VALUES]
    max_col = max((len(r) for r in values), default=0)
    return SheetResult(grid.name, grid.state, n, max_col, tables, row_kinds, grid.merged, errors)


def parse_file(path: Path) -> WorkbookResult:
    return WorkbookResult(path.name, [analyze_grid(g) for g in load_grids(path)])
