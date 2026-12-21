"""Framework-free building blocks shared by the HTTP server (main.py) and the in-browser build (browser.py).

Nothing here touches FastAPI, SQLite or the network, so the same code runs under CPython and Pyodide.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import uuid
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any

from .classify import guess_category, guess_district
from .engine.history import compact, compare
from .engine.run import SourceFile, is_number, norm
from .parser import SUPPORTED_EXTENSIONS, WorkbookResult
from .parser.excel import analyze_grid, load_grids

MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_FILES_PER_BATCH = 30


class NotFound(LookupError):
    """Something the caller asked for does not exist (the message is shown to the user)."""


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def repair_name(name: str) -> str:
    """Undo mojibake when a client sent CP949/UTF-8 bytes that were decoded as latin-1."""
    if not any("\x80" <= ch <= "\xff" for ch in name) or any(ord(ch) > 0xFF for ch in name):
        return name
    raw = name.encode("latin-1")
    for encoding in ("utf-8", "cp949"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return name


class BatchIngest:
    """Turns uploaded files into file records plus parse results, one batch at a time.

    Skips lock files, unsupported formats, oversized files, duplicates and anything past the per-batch limit,
    each with a reason the screen shows.
    """

    def __init__(self, aliases: dict[str, Any]):
        self.aliases = aliases
        self.seen: dict[str, str] = {}
        self.parsed_count = 0

    def add(self, rel_path: str, data: bytes, stored: Path) -> tuple[dict[str, Any], dict[str, Any] | None, list | None]:
        """Returns (record, parse result, grid values); `stored` is where the bytes are written when parsed."""
        rel_path = repair_name(rel_path or "unnamed")
        name = PurePosixPath(rel_path.replace("\\", "/")).name
        digest = hashlib.sha256(data).hexdigest()
        record = {"name": name, "rel_path": rel_path, "category": guess_category(rel_path, self.aliases),
                  "district": None, "district_source": None, "warning": None, "status": "skipped",
                  "status_reason": None, "size": len(data), "sha256": digest, "sheet_count": 0}
        ext = PurePosixPath(name).suffix.lower()
        if name.startswith("~$"):
            record["status_reason"] = "엑셀 잠금 파일이라 제외했어요"
        elif ext not in SUPPORTED_EXTENSIONS:
            record["status_reason"] = f"지원하지 않는 형식이에요 ({ext or '확장자 없음'})"
        elif len(data) > MAX_FILE_BYTES:
            record["status_reason"] = "50MB를 넘는 파일이에요"
        elif self.parsed_count >= MAX_FILES_PER_BATCH:
            record["status_reason"] = f"한 번에 {MAX_FILES_PER_BATCH}개까지만 분석해요"
        elif digest in self.seen:
            record["status_reason"] = f"'{self.seen[digest]}'와 같은 파일이에요"
        else:
            self.seen[digest] = name
            stored = stored.with_suffix(ext)
            stored.parent.mkdir(parents=True, exist_ok=True)
            stored.write_bytes(data)
            try:
                grids = load_grids(stored)
                result = WorkbookResult(name, [analyze_grid(g) for g in grids]).to_dict()
                meta_values = [v for s in result["sheets"] for t in s["tables"] for v in t["meta"].values()]
                guess = guess_district(name, meta_values, self.aliases)
                record.update(status="parsed", sheet_count=len(result["sheets"]), district=guess.district,
                              district_source=guess.source, warning=guess.warning, stored_path=str(stored))
                self.parsed_count += 1
                return record, result, [g.values for g in grids]
            except Exception as exc:  # a broken workbook must not stop the rest of the batch
                record.update(status="error", status_reason=f"읽지 못했어요: {exc}", stored_path=str(stored))
        return record, None, None


def sheet_summaries(parsed: dict[str, Any]) -> list[dict[str, Any]]:
    return [{
        "index": i, "name": s["name"], "state": s["state"], "max_row": s["max_row"], "max_col": s["max_col"],
        "table_count": len(s["tables"]), "total_row_count": sum(len(t["totals"]) for t in s["tables"]),
        "error_count": len(s["errors"]),
    } for i, s in enumerate(parsed["sheets"])]


FILE_FIELDS = ("id", "name", "rel_path", "category", "district", "district_source", "warning",
               "status", "status_reason", "size", "sheet_count")


def file_out(record: dict[str, Any], parsed: dict[str, Any] | None) -> dict[str, Any]:
    out = {k: record.get(k) for k in FILE_FIELDS}
    out["sheets"] = sheet_summaries(parsed) if record["status"] == "parsed" and parsed else []
    return out


def sheet_view(file_id: str, parsed: dict[str, Any], grids: list, sheet_index: int,
               max_rows: int = 300) -> dict[str, Any]:
    if not 0 <= sheet_index < len(parsed["sheets"]):
        raise NotFound("시트를 찾지 못했어요")
    sheet = parsed["sheets"][sheet_index]
    shown = grids[sheet_index][:max_rows]
    tables = [{
        "index": t["index"], "title": t["title"], "meta": t["meta"], "header_rows": t["header_rows"],
        "first_col": t["first_col"], "last_col": t["last_col"], "columns": t["columns"],
        "data_row_count": len(t["rows"]), "totals": t["totals"], "excluded": t["excluded"],
        "data_rows_preview": t["rows"][:20],
    } for t in sheet["tables"]]
    return {
        "file_id": file_id, "index": sheet_index, "name": sheet["name"], "state": sheet["state"],
        "max_row": sheet["max_row"], "max_col": sheet["max_col"], "shown_rows": len(shown),
        "grid": shown, "row_kinds": sheet["row_kinds"],
        "merged": [m for m in sheet["merged"] if m[0] <= max_rows], "errors": sheet["errors"], "tables": tables,
    }


def _column_profile(tables: list[dict[str, Any]], position_by_table: list[int | None]) -> dict[str, Any]:
    """Describe one column across files: number/text, and the distinct text values for filter pickers."""
    numbers = texts = 0
    values: Counter = Counter()
    for t, pos in zip(tables, position_by_table):
        if pos is None:
            continue
        for r in t["rows"]:
            v = r["values"][pos]
            if v is None or v == "":
                continue
            if is_number(v):
                numbers += 1
                values[v] += 1
            else:
                texts += 1
                values[norm(v)] += 1
    kind = "empty" if not numbers and not texts else "number" if numbers and not texts else \
        "text" if texts and not numbers else "mixed"
    distinct = [v for v, _ in values.most_common(60)]
    if kind == "number":
        distinct = sorted(distinct)
    return {"kind": kind, "values": distinct[:60], "distinct_count": len(values)}


def build_schema(files: list[SourceFile]) -> dict[str, Any]:
    """Categories → sheets → tables → columns, merged over the files of each category."""
    out: dict[str, Any] = {}
    for category in sorted({f.category or "기타" for f in files}):
        group = [f for f in files if (f.category or "기타") == category]
        sheets: dict[str, dict[str, Any]] = {}
        for f in group:
            for s in f.parsed["sheets"]:
                entry = sheets.setdefault(s["name"], {"name": s["name"], "file_count": 0, "tables": {}})
                entry["file_count"] += 1
                for t in s["tables"]:
                    entry["tables"].setdefault(t["index"], []).append(t)
        sheet_list = []
        for name, entry in sheets.items():
            tables = []
            for index, tlist in sorted(entry["tables"].items()):
                first = tlist[0]
                columns = []
                for c in first["columns"]:
                    positions = [next((i for i, x in enumerate(t["columns"]) if x["label"] == c["label"]), None)
                                 for t in tlist]
                    columns.append({"label": c["label"], "name": c["name"], **_column_profile(tlist, positions)})
                tables.append({"index": index, "title": first["title"], "file_count": len(tlist),
                               "data_rows": sum(len(t["rows"]) for t in tlist),
                               "total_rows": sum(len(t["totals"]) for t in tlist), "columns": columns})
            sheet_list.append({"name": name, "file_count": entry["file_count"], "tables": tables})
        out[category] = {"file_count": len(group), "districts": sorted({f.district or "" for f in group}),
                         "sheets": sheet_list}
    return {"categories": out}


def alias_problem(canonical: str, alias: str) -> str | None:
    """Why an alias would be pointless (shared by the server and the browser build)."""
    if norm(canonical) == norm(alias):
        return "같은 이름끼리는 대응할 필요가 없어요"
    return None


# ---------------------------------------------------------------- 실행 이력 (stage 4)


def make_run(job_name: str, batch: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """One saved run: made when the Excel file is downloaded. Keyed by job name + batch (a re-download replaces it)."""
    return {"id": new_id(), "job_name": job_name, "batch_id": batch["id"], "batch_created_at": batch["created_at"],
            "ran_at": now(), "check_status": result.get("check_status"),
            "sheet_titles": [s["title"] for s in result["sheets"]], "result": compact(result)}


def run_meta(run: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in run.items() if k != "result"}


def pick_base(runs: list[dict[str, Any]], job_name: str, batch_id: str,
              run_id: str | None = None) -> dict[str, Any] | None:
    """The run to compare with: the one asked for, else the newest run of the same job on another upload."""
    if run_id:
        found = next((r for r in runs if r["id"] == run_id), None)
        if found is None:
            raise NotFound("비교할 회차를 찾지 못했어요")
        return found
    same_job = [r for r in runs if r["job_name"] == job_name and r["batch_id"] != batch_id]
    return max(same_job, key=lambda r: r["ran_at"], default=None)


def comparison(result: dict[str, Any], base: dict[str, Any] | None) -> dict[str, Any]:
    if base is None:
        return {"base": None, "sheets": []}
    return {"base": run_meta(base), "sheets": compare(result, base["result"])}


# ---------------------------------------------------------------- 보고서 양식·백업 (stage 5)

MAX_TEMPLATE_BYTES = 10 * 1024 * 1024
BACKUP_VERSION = 1


class BadInput(ValueError):
    """The user sent something unusable (the message is shown to the user)."""


def make_template(name: str, data: bytes) -> dict[str, Any]:
    from .engine.report import template_marks

    if len(data) > MAX_TEMPLATE_BYTES:
        raise BadInput("양식 파일은 10MB까지 올릴 수 있어요")
    try:
        marks = template_marks(data)
    except Exception as exc:  # not a .docx (old .doc, a renamed file, a broken zip)
        raise BadInput("Word(.docx) 파일만 양식으로 쓸 수 있어요. .doc 파일은 Word에서 .docx로 저장해 주세요") from exc
    clean = (name or "양식").strip() or "양식"
    return {"id": new_id(), "name": clean, "size": len(data), "created_at": now(), "marks": marks}


def template_meta(t: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in t.items() if k != "data"}


def pick_compare(runs: list[dict[str, Any]], job_name: str, batch_id: str, choice: str | None) -> dict[str, Any] | None:
    """choice: 'none' | 'auto' (default) | a run id."""
    if choice == "none":
        return None
    return pick_base(runs, job_name, batch_id, None if choice in (None, "", "auto") else choice)


def report_values_for(job_name: str, result: dict[str, Any], batch: dict[str, Any],
                      base: dict[str, Any] | None) -> dict[str, Any]:
    from .engine.report import report_values

    return report_values(job_name, result, base["result"] if base else None, batch.get("created_at"),
                         base["ran_at"] if base else None)


def build_report(job_name: str, result: dict[str, Any], batch: dict[str, Any], base: dict[str, Any] | None,
                 template: bytes | None) -> tuple[bytes, dict[str, Any]]:
    """The filled Word file; without a template, the example template for this job is filled."""
    from .engine.report import fill_template, sample_template

    values = report_values_for(job_name, result, batch, base)
    source = template if template is not None else sample_template(job_name, result, with_change=True)
    return fill_template(source, values, result)


def check_report(job_name: str, result: dict[str, Any], batch: dict[str, Any], base: dict[str, Any] | None,
                 template: bytes | None) -> dict[str, Any]:
    from .engine.report import check_template, fmt, fmt_delta, sample_template

    values = report_values_for(job_name, result, batch, base)
    source = template if template is not None else sample_template(job_name, result, with_change=True)
    out = check_template(source, values, result)
    out["base"] = run_meta(base) if base else None
    out["values"] = [{"name": k, "value": fmt_delta(v) if k.endswith(".증감") else fmt(v)} for k, v in values.items()]
    out["tables"] = [s["title"] for s in result["sheets"]]
    return out


def make_backup(jobs: list, aliases: list, runs: list, templates: list[dict[str, Any]]) -> dict[str, Any]:
    """Everything worth keeping between uploads (not the uploads themselves): one JSON file."""
    import base64

    return {"app": "업무자료 자동 집계", "version": BACKUP_VERSION, "created_at": now(), "jobs": jobs,
            "aliases": aliases, "runs": runs,
            "templates": [{**template_meta(t), "data": base64.b64encode(t["data"]).decode("ascii")} for t in templates]}


def read_backup(data: Any) -> dict[str, list[dict[str, Any]]]:
    import base64

    if not isinstance(data, dict) or data.get("version") != BACKUP_VERSION:
        raise BadInput("이 앱의 백업 파일이 아니에요")
    try:
        templates = [{**t, "data": base64.b64decode(t["data"])} for t in data.get("templates", [])]
        return {"jobs": list(data.get("jobs", [])), "aliases": list(data.get("aliases", [])),
                "runs": list(data.get("runs", [])), "templates": templates}
    except (KeyError, TypeError, ValueError) as exc:
        raise BadInput("백업 파일이 손상됐어요") from exc
