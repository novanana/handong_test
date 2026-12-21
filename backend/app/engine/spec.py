"""조회 명세: what to read, how to filter and group it, and what goes into each output sheet.

The same structure is produced by the 집계 screen today and by the chat assistant in stage 3, so it is
plain data that can be saved, shown and re-run.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

FilterOp = Literal["in", "not_in", "eq", "ne", "contains", "gt", "gte", "lt", "lte", "not_empty", "empty"]


class Source(BaseModel):
    category: str = Field(description="조사 종류, e.g. CCTV조사")
    sheet: str = Field(description="시트 이름, e.g. summary")
    table: int = Field(0, description="시트 안 표 번호 (0부터)")


class Filter(BaseModel):
    column: str
    op: FilterOp = "in"
    values: list[str | int | float] = []


class Measure(BaseModel):
    column: str | None = Field(None, description="합산할 열. count는 비워 둠")
    agg: Literal["sum", "count", "avg", "min", "max"] = "sum"
    label: str | None = None


class Chart(BaseModel):
    """A chart under an aggregate sheet: one bar/point per output row (분구 + 묶음), one series per measure."""
    type: Literal["bar", "line"] = "bar"
    measures: list[int] = []  # indexes into OutputSheet.measures; empty = the first measure


class OutputSheet(BaseModel):
    title: str
    kind: Literal["aggregate", "totals", "list"]
    source: Source
    filters: list[Filter] = []
    group_by: list[str] = []  # aggregate: columns to group by (분구 is always the first group)
    measures: list[Measure] = []  # aggregate
    columns: list[str] = []  # totals/list: columns to show; empty = all
    skip_empty_columns: bool = True  # totals: drop columns that are empty in every total row
    chart: Chart | None = None  # aggregate: draw a chart in the preview and the exported sheet


class Job(BaseModel):
    name: str = "집계"
    sheets: list[OutputSheet]
    auto_run: bool = False  # 자동 집계 조건: run on every upload and shown first on the batch page
