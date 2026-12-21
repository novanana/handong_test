"""보고서 양식: fill a Word (.docx) template with the numbers of a run. No AI writes anything here.

The template is the user's own Word file. Two kinds of marks:
  {{시트이름.행.열}}   → one number, e.g. {{CCTV_관경별공법수량.합계.부분굴착(m)}}
                         행 = 합계 | <분구> 소계 | <분구> <묶음 값…> (집계) · 합계 | <분구> (총계·목록)
                         {{시트이름.행수}} = 결과 행 수; add .증감 / .직전 for the change since / value of the last run
                         plus {{작업이름}} {{작성일}} {{자료일}} {{직전회차일}}
  {{표:시트이름}}      → alone in a paragraph: replaced by that result sheet as a Word table
Spaces inside a mark do not matter. A mark that matches nothing stays in the file as it was and is reported,
so nothing silently goes missing (the same rule as the 검산).
"""
from __future__ import annotations

import datetime as dt
import io
import re
from typing import Any

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from docx.text.paragraph import Paragraph

from .aliases import norm
from .run import RATIO_RE, _round, is_number

MARK = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
TABLE_PREFIX = "표:"


# ---------------------------------------------------------------- values


def fmt(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return str(v)
    if is_number(v):
        v = _round(float(v))
        return f"{v:,}" if isinstance(v, int) else f"{v:,.3f}".rstrip("0").rstrip(".")
    return str(v)


def fmt_delta(v: Any) -> str:
    if not is_number(v):
        return "" if v is None else str(v)
    return ("+" if v > 0 else "") + fmt(v) if v != 0 else "0"


def _row_name(district: str | None, groups: list[Any]) -> str:
    return " ".join(str(x) for x in [district or "(분구 없음)", *groups] if x not in (None, ""))


def sheet_values(sheet: dict[str, Any]) -> dict[str, Any]:
    """'행.열' → number for one result sheet (full or compact run)."""
    out: dict[str, Any] = {}
    rows = sheet["rows"]
    out["행수"] = len(rows)
    if sheet["kind"] == "aggregate":
        labels = sheet["measure_labels"]
        for r in rows:
            for label, v in zip(labels, r["values"]):
                out[f"{_row_name(r['district'], r['groups'])}.{label}"] = v
        for j, label in enumerate(labels):
            by_district: dict[str, float] = {}
            for r in rows:
                key = r["district"] or "(분구 없음)"
                by_district[key] = by_district.get(key, 0) + (r["values"][j] or 0)
            for d, total in by_district.items():
                out[f"{d} 소계.{label}"] = _round(total)
            out[f"합계.{label}"] = _round(sum(by_district.values()))
        return out
    labels, numeric = sheet["labels"], sheet.get("numeric") or [False] * len(sheet["labels"])
    for j, (label, is_num) in enumerate(zip(labels, numeric)):
        sums: dict[str, float] = {}
        firsts: dict[str, Any] = {}
        for r in rows:
            key = r["district"] or "(분구 없음)"
            v = r["values"][j]
            firsts.setdefault(key, v)
            if is_number(v):
                sums[key] = sums.get(key, 0) + v
        additive = is_num and not RATIO_RE.search(label)
        for d in firsts:
            # a ratio or a text column is only meaningful per row: take it when the 분구 has one row
            if additive:
                out[f"{d}.{label}"] = _round(sums.get(d, 0))
            elif sum(1 for r in rows if (r["district"] or "(분구 없음)") == d) == 1:
                out[f"{d}.{label}"] = firsts[d]
        if additive:
            out[f"합계.{label}"] = _round(sum(sums.values()))
    return out


def report_values(job_name: str, result: dict[str, Any], base: dict[str, Any] | None = None,
                  batch_created_at: str | None = None, base_ran_at: str | None = None,
                  today: dt.date | None = None) -> dict[str, Any]:
    """Every name a template can use → its value (numbers stay numbers; formatting happens when filling)."""
    values: dict[str, Any] = {
        "작업이름": job_name,
        "작성일": (today or dt.date.today()).isoformat(),
        "자료일": (batch_created_at or "")[:10],
        "직전회차일": (base_ran_at or "")[:10],
    }
    base_sheets = {norm(s["title"]): sheet_values(s) for s in (base or {}).get("sheets", [])}
    for s in result["sheets"]:
        cur = sheet_values(s)
        prev = base_sheets.get(norm(s["title"]))
        for key, v in cur.items():
            values[f"{s['title']}.{key}"] = v
            if base is None:  # first cycle: nothing to compare with, so the marks read "-" instead of failing
                values[f"{s['title']}.{key}.직전"] = values[f"{s['title']}.{key}.증감"] = "-"
            if prev is not None and key in prev:
                values[f"{s['title']}.{key}.직전"] = prev[key]
                if is_number(v) and is_number(prev[key]):
                    values[f"{s['title']}.{key}.증감"] = _round(v - prev[key])
    return values


def _lookup(values: dict[str, Any]) -> dict[str, tuple[str, Any]]:
    return {norm(k): (k, v) for k, v in values.items()}


# ---------------------------------------------------------------- filling


def _paragraphs(doc) -> list[Paragraph]:
    """Body, table cells (nested too), headers and footers."""
    out: list[Paragraph] = []

    def walk(container) -> None:
        out.extend(container.paragraphs)
        for t in getattr(container, "tables", []):
            for row in t.rows:
                for cell in row.cells:
                    walk(cell)

    walk(doc)
    for section in doc.sections:
        for part in (section.header, section.footer, section.first_page_header, section.first_page_footer):
            if part is not None and not part.is_linked_to_previous:
                walk(part)
    return out


def _replace_in_runs(p: Paragraph, start: int, end: int, text: str) -> None:
    """Replace characters [start, end) of the paragraph's run text, keeping the first run's formatting.
    Word often splits '{{…}}' over several runs, so the mark is cut out of each run it touches."""
    pos = 0
    first = True
    for run in p.runs:
        r_start, r_end = pos, pos + len(run.text)
        pos = r_end
        if r_end <= start or r_start >= end:
            continue
        a, b = max(start, r_start) - r_start, min(end, r_end) - r_start
        run.text = run.text[:a] + (text if first else "") + run.text[b:]
        first = False


def _fill_paragraph(p: Paragraph, lookup: dict[str, tuple[str, Any]], used: dict[str, Any], missing: list[str]) -> None:
    text = "".join(r.text for r in p.runs)
    if "{{" not in text:
        return
    for m in reversed(list(MARK.finditer(text))):
        name = m.group(1)
        if name.replace(" ", "").startswith(TABLE_PREFIX):
            continue
        found = lookup.get(norm(name))
        if found is None:
            missing.append(name)
            continue
        key, v = found
        used[key] = v
        _replace_in_runs(p, m.start(), m.end(), fmt_delta(v) if key.endswith(".증감") else fmt(v))


def _set_borders(table) -> None:
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "4")
        el.set(qn("w:color"), "A6A6A6")
        borders.append(el)
    tbl_pr.append(borders)


def _shade(cell, color: str) -> None:
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), color)
    cell._tc.get_or_add_tcPr().append(shd)


def table_rows(sheet: dict[str, Any]) -> tuple[list[str], list[tuple[list[Any], str]]]:
    """Header and (cells, style) rows as the preview shows them: style '' | 'sub' | 'total'."""
    if sheet["kind"] == "aggregate":
        header = ["분구", *sheet["group_labels"], *sheet["measure_labels"]]
        rows: list[tuple[list[Any], str]] = []
        n = len(sheet["measure_labels"])
        districts = list(dict.fromkeys(r["district"] for r in sheet["rows"]))
        for d in districts:
            mine = [r for r in sheet["rows"] if r["district"] == d]
            for r in mine:
                rows.append(([d or "(분구 없음)", *r["groups"], *r["values"]], ""))
            if sheet["group_labels"]:
                sums = [_round(sum(r["values"][j] or 0 for r in mine)) for j in range(n)]
                rows.append(([f"{d or '(분구 없음)'} 소계", *[""] * len(sheet["group_labels"]), *sums], "sub"))
        totals = [_round(sum(r["values"][j] or 0 for r in sheet["rows"])) for j in range(n)]
        rows.append((["합계", *[""] * len(sheet["group_labels"]), *totals], "total"))
        return header, rows
    header = ["분구", *sheet["labels"]]
    rows = [([r["district"] or "(분구 없음)", *r["values"]], "") for r in sheet["rows"]]
    if sheet["kind"] == "totals" and sheet["rows"]:
        numeric = sheet.get("numeric") or [False] * len(sheet["labels"])
        tot = []
        for j, (label, is_num) in enumerate(zip(sheet["labels"], numeric)):
            tot.append(_round(sum(r["values"][j] or 0 for r in sheet["rows"] if is_number(r["values"][j])))
                       if is_num and not RATIO_RE.search(label) else "")
        rows.append((["합계", *tot], "total"))
    return header, rows


def _insert_table(doc, anchor: Paragraph, sheet: dict[str, Any]) -> None:
    header, rows = table_rows(sheet)
    table = doc.add_table(rows=1 + len(rows), cols=len(header))
    try:
        table.style = doc.styles["Table Grid"]
    except KeyError:
        _set_borders(table)
    small = Pt(9 if len(header) <= 8 else 8 if len(header) <= 14 else 7)

    def put(cell, value: Any, bold: bool = False, fill: str | None = None) -> None:
        cell.text = ""
        para = cell.paragraphs[0]
        run = para.add_run(fmt(value))
        run.font.size, run.bold = small, bold
        if is_number(value):
            para.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        if fill:
            _shade(cell, fill)

    for j, label in enumerate(header):
        put(table.rows[0].cells[j], label, bold=True, fill="DDEBF7")
    for i, (cells, style) in enumerate(rows, start=1):
        fill = {"sub": "F2F2F2", "total": "FFF2CC"}.get(style)
        for j, v in enumerate(cells):
            put(table.rows[i].cells[j], v, bold=bool(style), fill=fill)
    anchor._p.addnext(table._tbl)
    anchor._p.getparent().remove(anchor._p)


def _table_marks(doc) -> list[tuple[Paragraph, str]]:
    out = []
    for p in doc.paragraphs:  # tables go in the body only
        text = "".join(r.text for r in p.runs).strip()
        m = MARK.fullmatch(text)
        if m and m.group(1).replace(" ", "").startswith(TABLE_PREFIX):
            out.append((p, m.group(1).split(":", 1)[1].strip()))
    return out


def fill_template(template: bytes, values: dict[str, Any], result: dict[str, Any]) -> tuple[bytes, dict[str, Any]]:
    """Returns the filled .docx and a report: which marks were filled and which matched nothing."""
    doc = Document(io.BytesIO(template))
    lookup = _lookup(values)
    used: dict[str, Any] = {}
    missing: list[str] = []
    sheets = {norm(s["title"]): s for s in result["sheets"]}
    tables, missing_tables = [], []
    for p, name in _table_marks(doc):
        sheet = sheets.get(norm(name))
        if sheet is None:
            missing_tables.append(name)
            continue
        _insert_table(doc, p, sheet)
        tables.append(sheet["title"])
    for p in _paragraphs(doc):
        _fill_paragraph(p, lookup, used, missing)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue(), {"used": [{"name": k, "value": v} for k, v in used.items()],
                            "missing": sorted(set(missing)), "tables": tables, "missing_tables": missing_tables}


def template_marks(template: bytes) -> list[str]:
    """Every {{…}} in a template, in order (tables too), for the 점검 screen and the template list."""
    doc = Document(io.BytesIO(template))
    seen: dict[str, None] = {}
    for p in _paragraphs(doc):
        for m in MARK.finditer("".join(r.text for r in p.runs)):
            seen.setdefault(m.group(1).strip(), None)
    return list(seen)


def check_template(template: bytes, values: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    lookup = _lookup(values)
    sheets = {norm(s["title"]) for s in result["sheets"]}
    marks = []
    for name in template_marks(template):
        if name.replace(" ", "").startswith(TABLE_PREFIX):
            table = name.split(":", 1)[1].strip()
            marks.append({"name": name, "kind": "table", "found": norm(table) in sheets, "value": None})
        else:
            hit = lookup.get(norm(name))
            marks.append({"name": name, "kind": "value", "found": hit is not None,
                          "value": (fmt_delta(hit[1]) if hit[0].endswith(".증감") else fmt(hit[1])) if hit else None})
    return {"marks": marks, "missing": [m["name"] for m in marks if not m["found"]]}


# ---------------------------------------------------------------- example template


def sample_template(job_name: str, result: dict[str, Any], with_change: bool = False) -> bytes:
    """A starting template for this job: fixed sentences with marks for each sheet's totals, then its table.
    The user edits it in Word (wording, order, company layout) and uploads it back as their template."""
    doc = Document()
    widest = max((len(table_rows(s)[0]) for s in result["sheets"]), default=0)
    if widest > 10:  # wide result tables: landscape pages
        section = doc.sections[0]
        section.orientation = WD_ORIENT.LANDSCAPE
        section.page_width, section.page_height = section.page_height, section.page_width
    style = doc.styles["Normal"]
    style.font.name = "맑은 고딕"
    style.element.rPr.rFonts.set(qn("w:eastAsia"), "맑은 고딕")
    style.font.size = Pt(10)
    doc.add_heading("{{작업이름}} 결과 보고", level=1)
    doc.add_paragraph("작성일: {{작성일}} · 자료: {{자료일}} 업로드분")
    hint = doc.add_paragraph()
    run = hint.add_run("이 파일은 예시 양식이에요. 문장은 자유롭게 고치고, 두 겹 중괄호 안의 이름은 그대로 두세요. "
                       "'표:'로 시작하는 이름 하나만 있는 줄은 표로 바뀌어요. 다 고치면 이 안내 문단은 지우세요.")
    run.font.size, run.font.color.rgb = Pt(8), RGBColor(0x80, 0x80, 0x80)
    for i, s in enumerate(result["sheets"], start=1):
        title = s["title"]
        doc.add_heading(f"{i}. {title}", level=2)
        if s["kind"] == "aggregate":
            totals = [sum(r["values"][j] or 0 for r in s["rows"]) for j in range(len(s["measure_labels"]))]
            # the charted columns are the ones that matter; otherwise the first columns that are not all 0
            picked = (s.get("chart") or {}).get("measures") or [j for j, t in enumerate(totals) if t] or [0]
            for label in [s["measure_labels"][j] for j in picked][:4]:
                text = f"{label} 합계는 {{{{{title}.합계.{label}}}}}이다."
                if with_change:
                    text += f" (직전 회차 대비 {{{{{title}.합계.{label}.증감}}}})"
                doc.add_paragraph(text, style="List Bullet")
        elif s["kind"] == "totals":
            numeric = s.get("numeric") or []
            labels = [l for l, n in zip(s["labels"], numeric) if n and not RATIO_RE.search(l)][:3]
            for label in labels:
                doc.add_paragraph(f"{label} 합계는 {{{{{title}.합계.{label}}}}}이다.", style="List Bullet")
        else:
            doc.add_paragraph(f"대상은 모두 {{{{{title}.행수}}}}건이다.", style="List Bullet")
        doc.add_paragraph(f"{{{{{TABLE_PREFIX}{title}}}}}")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
