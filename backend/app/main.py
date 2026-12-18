"""HTTP API: upload survey files, parse them, and show how each sheet was understood."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from contextlib import asynccontextmanager

from collections import Counter
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

from . import config, db
from .assistant import AssistantUnavailable, chat_turn, get_client
from .classify import guess_category, guess_district, load_aliases
from .engine import Job, SourceFile, SpecError, run_job
from .engine.aliases import AliasBook
from .engine.check import check_job
from .engine.export import export_job
from .engine.run import is_number, norm
from .parser import SUPPORTED_EXTENSIONS, WorkbookResult
from .parser.excel import analyze_grid, load_grids


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init()
    yield


app = FastAPI(title="업무자료 자동 집계 API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


def _repair_name(name: str) -> str:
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


def _parsed_path(file_id: str) -> Path:
    return config.PARSED_DIR / f"{file_id}.json"


def _grid_path(file_id: str) -> Path:
    return config.PARSED_DIR / f"{file_id}.grid.json"


def _read_json(path: Path) -> Any:
    if not path.exists():
        raise HTTPException(404, "분석 결과가 없는 파일이에요")
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=64)
def _load_parsed(file_id: str) -> dict[str, Any]:
    return _read_json(_parsed_path(file_id))


@lru_cache(maxsize=8)
def _load_grids(file_id: str) -> list[list[list[Any]]]:
    return _read_json(_grid_path(file_id))


def _sheet_summaries(parsed: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for i, s in enumerate(parsed["sheets"]):
        out.append({
            "index": i,
            "name": s["name"],
            "state": s["state"],
            "max_row": s["max_row"],
            "max_col": s["max_col"],
            "table_count": len(s["tables"]),
            "total_row_count": sum(len(t["totals"]) for t in s["tables"]),
            "error_count": len(s["errors"]),
        })
    return out


def _file_out(row: dict[str, Any]) -> dict[str, Any]:
    out = {k: row[k] for k in ("id", "name", "rel_path", "category", "district", "district_source", "warning",
                               "status", "status_reason", "size", "sheet_count")}
    out["sheets"] = _sheet_summaries(_load_parsed(row["id"])) if row["status"] == "parsed" else []
    return out


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/batches")
def create_batch(files: list[UploadFile] = File(...), paths: list[str] | None = Form(None)) -> dict[str, Any]:
    if len(files) > config.MAX_FILES_PER_BATCH * 2:
        raise HTTPException(400, f"한 번에 올릴 수 있는 파일은 {config.MAX_FILES_PER_BATCH}개예요")
    batch_id = _new_id()
    db.execute("INSERT INTO batches (id, created_at) VALUES (?, ?)", batch_id, _now())
    batch_dir = config.UPLOAD_DIR / batch_id
    batch_dir.mkdir(parents=True, exist_ok=True)
    config.PARSED_DIR.mkdir(parents=True, exist_ok=True)
    aliases = load_aliases()
    seen_hashes: dict[str, str] = {}
    parsed_count = 0

    for i, upload in enumerate(files):
        rel_path = _repair_name((paths[i] if paths and i < len(paths) and paths[i] else upload.filename) or "unnamed")
        name = PurePosixPath(rel_path.replace("\\", "/")).name
        file_id = _new_id()
        data = upload.file.read()
        digest = hashlib.sha256(data).hexdigest()
        record = {"id": file_id, "batch_id": batch_id, "name": name, "rel_path": rel_path,
                  "category": guess_category(rel_path, aliases), "district": None, "district_source": None,
                  "warning": None, "status": "skipped", "status_reason": None, "size": len(data), "sha256": digest,
                  "stored_path": None, "sheet_count": 0, "created_at": _now()}

        ext = PurePosixPath(name).suffix.lower()
        if name.startswith("~$"):
            record["status_reason"] = "엑셀 잠금 파일이라 제외했어요"
        elif ext not in SUPPORTED_EXTENSIONS:
            record["status_reason"] = f"지원하지 않는 형식이에요 ({ext or '확장자 없음'})"
        elif len(data) > config.MAX_FILE_BYTES:
            record["status_reason"] = "50MB를 넘는 파일이에요"
        elif parsed_count >= config.MAX_FILES_PER_BATCH:
            record["status_reason"] = f"한 번에 {config.MAX_FILES_PER_BATCH}개까지만 분석해요"
        elif digest in seen_hashes:
            record["status_reason"] = f"'{seen_hashes[digest]}'와 같은 파일이에요"
        else:
            seen_hashes[digest] = name
            stored = batch_dir / f"{file_id}{ext}"
            stored.write_bytes(data)
            record["stored_path"] = str(stored)
            try:
                grids = load_grids(stored)
                result = WorkbookResult(name, [analyze_grid(g) for g in grids]).to_dict()
                _parsed_path(file_id).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
                _grid_path(file_id).write_text(json.dumps([g.values for g in grids], ensure_ascii=False),
                                               encoding="utf-8")
                meta_values = [v for s in result["sheets"] for t in s["tables"] for v in t["meta"].values()]
                guess = guess_district(name, meta_values, aliases)
                record.update(status="parsed", sheet_count=len(result["sheets"]), district=guess.district,
                              district_source=guess.source, warning=guess.warning)
                parsed_count += 1
            except Exception as exc:  # a broken workbook must not stop the rest of the batch
                record.update(status="error", status_reason=f"읽지 못했어요: {exc}")

        columns = list(record)
        db.execute(f"INSERT INTO files ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
                   *record.values())
    return get_batch(batch_id)


@app.get("/api/batches")
def list_batches() -> list[dict[str, Any]]:
    return db.rows(
        "SELECT b.id, b.created_at, COUNT(f.id) AS file_count,"
        " SUM(CASE WHEN f.status = 'parsed' THEN 1 ELSE 0 END) AS parsed_count"
        " FROM batches b LEFT JOIN files f ON f.batch_id = b.id GROUP BY b.id ORDER BY b.created_at DESC"
    )


@app.get("/api/batches/{batch_id}")
def get_batch(batch_id: str) -> dict[str, Any]:
    batch = db.rows("SELECT * FROM batches WHERE id = ?", batch_id)
    if not batch:
        raise HTTPException(404, "업로드 묶음을 찾지 못했어요")
    files = db.rows("SELECT * FROM files WHERE batch_id = ? ORDER BY category, district, name", batch_id)
    return {**batch[0], "files": [_file_out(f) for f in files]}


class FilePatch(BaseModel):
    district: str | None = None
    category: str | None = None


@app.patch("/api/files/{file_id}")
def patch_file(file_id: str, body: FilePatch) -> dict[str, Any]:
    found = db.rows("SELECT * FROM files WHERE id = ?", file_id)
    if not found:
        raise HTTPException(404, "파일을 찾지 못했어요")
    if body.district is not None:
        db.execute("UPDATE files SET district = ?, district_source = '사용자 지정', warning = NULL WHERE id = ?",
                   body.district, file_id)
    if body.category is not None:
        db.execute("UPDATE files SET category = ? WHERE id = ?", body.category, file_id)
    return _file_out(db.rows("SELECT * FROM files WHERE id = ?", file_id)[0])


@app.get("/api/files/{file_id}/sheets/{sheet_index}")
def get_sheet(file_id: str, sheet_index: int, max_rows: int = 300) -> dict[str, Any]:
    parsed = _load_parsed(file_id)
    if not 0 <= sheet_index < len(parsed["sheets"]):
        raise HTTPException(404, "시트를 찾지 못했어요")
    sheet = parsed["sheets"][sheet_index]
    shown = _load_grids(file_id)[sheet_index][:max_rows]
    tables = []
    for t in sheet["tables"]:
        tables.append({
            "index": t["index"], "title": t["title"], "meta": t["meta"], "header_rows": t["header_rows"],
            "first_col": t["first_col"], "last_col": t["last_col"], "columns": t["columns"],
            "data_row_count": len(t["rows"]), "totals": t["totals"], "excluded": t["excluded"],
            "data_rows_preview": t["rows"][:20],
        })
    return {
        "file_id": file_id, "index": sheet_index, "name": sheet["name"], "state": sheet["state"],
        "max_row": sheet["max_row"], "max_col": sheet["max_col"], "shown_rows": len(shown),
        "grid": shown, "row_kinds": sheet["row_kinds"],
        "merged": [m for m in sheet["merged"] if m[0] <= max_rows], "errors": sheet["errors"], "tables": tables,
    }


# ---------------------------------------------------------------- stage 2: 집계


def _source_files(batch_id: str) -> list[SourceFile]:
    if not db.rows("SELECT id FROM batches WHERE id = ?", batch_id):
        raise HTTPException(404, "업로드 묶음을 찾지 못했어요")
    rows = db.rows("SELECT * FROM files WHERE batch_id = ? AND status = 'parsed' ORDER BY name", batch_id)
    return [SourceFile(r["id"], r["name"], r["district"], r["category"], _load_parsed(r["id"])) for r in rows]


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


@app.get("/api/batches/{batch_id}/schema")
def batch_schema(batch_id: str) -> dict[str, Any]:
    """Categories → sheets → tables → columns, merged over the files of each category."""
    files = _source_files(batch_id)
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


def _alias_book() -> AliasBook:
    return AliasBook.from_rows(db.rows("SELECT * FROM aliases"))


def _run(batch_id: str, job: Job) -> dict[str, Any]:
    try:
        return run_job(job, _source_files(batch_id), list(load_aliases()["districts"]), _alias_book())
    except SpecError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/batches/{batch_id}/check")
def check_batch_job(batch_id: str, job: Job) -> dict[str, Any]:
    """실행 전 점검: what the job names that these files don't have, with candidates to map it to."""
    issues = check_job(job, _source_files(batch_id), _alias_book())
    return {"issues": issues, "blocking": any(i["level"] == "error" for i in issues)}


@app.post("/api/batches/{batch_id}/run")
def run_batch_job(batch_id: str, job: Job) -> dict[str, Any]:
    return _run(batch_id, job)


@app.post("/api/batches/{batch_id}/export")
def export_batch_job(batch_id: str, job: Job) -> Response:
    data = export_job(job, _run(batch_id, job))
    filename = f"{job.name or '집계'}.xlsx"
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=\"export.xlsx\"; filename*=UTF-8''{quote(filename)}"},
    )


class JobIn(BaseModel):
    name: str
    spec: Job


@app.get("/api/jobs")
def list_jobs() -> list[dict[str, Any]]:
    return [{**r, "spec": json.loads(r["spec"])} for r in db.rows("SELECT * FROM jobs ORDER BY updated_at DESC")]


@app.post("/api/jobs")
def save_job(body: JobIn) -> dict[str, Any]:
    """Save by name: saving again under the same name replaces the earlier version."""
    existing = db.rows("SELECT id FROM jobs WHERE name = ?", body.name)
    job_id = existing[0]["id"] if existing else _new_id()
    spec = body.spec.model_copy(update={"name": body.name})
    db.execute("INSERT OR REPLACE INTO jobs (id, name, spec, updated_at) VALUES (?, ?, ?, ?)",
               job_id, body.name, spec.model_dump_json(), _now())
    return {"id": job_id, "name": body.name, "spec": spec.model_dump(), "updated_at": _now()}


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str) -> dict[str, str]:
    db.execute("DELETE FROM jobs WHERE id = ?", job_id)
    return {"status": "deleted"}


def _job_row(job_id: str) -> dict[str, Any]:
    found = db.rows("SELECT * FROM jobs WHERE id = ?", job_id)
    if not found:
        raise HTTPException(404, "작업을 찾지 못했어요")
    return {**found[0], "spec": json.loads(found[0]["spec"])}


class JobRename(BaseModel):
    name: str


@app.patch("/api/jobs/{job_id}")
def rename_job(job_id: str, body: JobRename) -> dict[str, Any]:
    row = _job_row(job_id)
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "이름을 입력해 주세요")
    if db.rows("SELECT id FROM jobs WHERE name = ? AND id != ?", name, job_id):
        raise HTTPException(409, f"'{name}' 이름의 작업이 이미 있어요")
    spec = {**row["spec"], "name": name}
    db.execute("UPDATE jobs SET name = ?, spec = ?, updated_at = ? WHERE id = ?",
               name, json.dumps(spec, ensure_ascii=False), _now(), job_id)
    return _job_row(job_id)


@app.post("/api/jobs/{job_id}/duplicate")
def duplicate_job(job_id: str) -> dict[str, Any]:
    row = _job_row(job_id)
    taken = {r["name"] for r in db.rows("SELECT name FROM jobs")}
    n, name = 1, f"{row['name']} (복사본)"
    while name in taken:
        n += 1
        name = f"{row['name']} (복사본 {n})"
    return save_job(JobIn(name=name, spec=Job.model_validate(row["spec"])))


@app.get("/api/jobs/{job_id}/download")
def download_job(job_id: str) -> Response:
    row = _job_row(job_id)
    data = json.dumps(row["spec"], ensure_ascii=False, indent=2).encode("utf-8")
    return Response(data, media_type="application/json", headers={
        "Content-Disposition": f"attachment; filename=\"job.json\"; filename*=UTF-8''{quote(row['name'] + '.json')}"})


# ---------------------------------------------------------------- stage 3: 별칭 사전


class AliasIn(BaseModel):
    kind: Literal["sheet", "column", "value"]
    category: str
    sheet: str = ""
    column: str = ""
    canonical: str
    alias: str


@app.get("/api/aliases")
def list_aliases() -> list[dict[str, Any]]:
    return db.rows("SELECT * FROM aliases ORDER BY created_at DESC")


@app.post("/api/aliases")
def add_alias(body: AliasIn) -> dict[str, Any]:
    if norm(body.canonical) == norm(body.alias):
        raise HTTPException(400, "같은 이름끼리는 대응할 필요가 없어요")
    sheet = "" if body.kind == "sheet" else body.sheet
    column = body.column if body.kind == "value" else ""
    existing = db.rows("SELECT * FROM aliases WHERE kind = ? AND category = ? AND sheet = ? AND column_name = ?"
                       " AND canonical = ? AND alias = ?", body.kind, body.category, sheet, column,
                       body.canonical, body.alias)
    if existing:
        return existing[0]
    alias_id = _new_id()
    db.execute("INSERT INTO aliases (id, kind, category, sheet, column_name, canonical, alias, created_at)"
               " VALUES (?, ?, ?, ?, ?, ?, ?, ?)", alias_id, body.kind, body.category, sheet, column,
               body.canonical, body.alias, _now())
    return db.rows("SELECT * FROM aliases WHERE id = ?", alias_id)[0]


@app.delete("/api/aliases/{alias_id}")
def delete_alias(alias_id: str) -> dict[str, str]:
    db.execute("DELETE FROM aliases WHERE id = ?", alias_id)
    return {"status": "deleted"}


# ---------------------------------------------------------------- stage 3: 채팅 지시


@app.get("/api/assistant/status")
def assistant_status() -> dict[str, Any]:
    from .assistant.chat import MODEL

    if not config.CHAT_ENABLED:
        return {"enabled": False, "available": False, "model": MODEL,
                "message": "AI 채팅은 꺼져 있어요 (REPORT_ENABLE_CHAT=1로 켤 수 있어요)."}
    try:
        get_client()
        return {"enabled": True, "available": True, "model": MODEL, "message": None}
    except AssistantUnavailable as exc:
        return {"enabled": True, "available": False, "model": MODEL, "message": str(exc)}


def _require_chat() -> None:
    if not config.CHAT_ENABLED:
        raise HTTPException(403, "AI 채팅은 꺼져 있어요. 백엔드를 REPORT_ENABLE_CHAT=1로 실행하면 켜져요.")


@app.post("/api/batches/{batch_id}/chats")
def create_chat(batch_id: str) -> dict[str, Any]:
    _require_chat()
    _source_files(batch_id)  # 404 when the batch does not exist
    chat_id = _new_id()
    db.execute("INSERT INTO chats (id, batch_id, messages, transcript, updated_at) VALUES (?, ?, '[]', '[]', ?)",
               chat_id, batch_id, _now())
    return {"id": chat_id, "batch_id": batch_id, "transcript": []}


def _load_chat(chat_id: str) -> dict[str, Any]:
    found = db.rows("SELECT * FROM chats WHERE id = ?", chat_id)
    if not found:
        raise HTTPException(404, "대화를 찾지 못했어요")
    row = found[0]
    return {**row, "messages": json.loads(row["messages"]), "transcript": json.loads(row["transcript"])}


@app.get("/api/chats/{chat_id}")
def get_chat(chat_id: str) -> dict[str, Any]:
    chat = _load_chat(chat_id)
    return {"id": chat["id"], "batch_id": chat["batch_id"], "transcript": chat["transcript"]}


class ChatMessageIn(BaseModel):
    text: str
    job: Job | None = None


@app.post("/api/chats/{chat_id}/messages")
def post_chat_message(chat_id: str, body: ChatMessageIn) -> StreamingResponse:
    _require_chat()
    chat = _load_chat(chat_id)
    if not body.text.strip():
        raise HTTPException(400, "지시를 입력해 주세요")
    files = _source_files(chat["batch_id"])
    schema = batch_schema(chat["batch_id"])
    districts = list(load_aliases()["districts"])
    messages, transcript = chat["messages"], chat["transcript"]
    transcript.append({"role": "user", "text": body.text})
    reply: dict[str, Any] = {"role": "assistant", "text": "", "tools": [], "proposal": None, "error": None}
    transcript.append(reply)

    def save() -> None:
        db.execute("UPDATE chats SET messages = ?, transcript = ?, updated_at = ? WHERE id = ?",
                   json.dumps(messages, ensure_ascii=False, default=str),
                   json.dumps(transcript, ensure_ascii=False, default=str), _now(), chat_id)

    def events():
        try:
            client = get_client()
            for event in chat_turn(messages, body.text, body.job.model_dump() if body.job else None, schema,
                                   files, districts, client=client, save=save):
                if event["type"] == "text":
                    reply["text"] += event["text"]
                elif event["type"] == "tool":
                    reply["tools"].append({"label": event["label"], "ok": None, "detail": ""})
                elif event["type"] == "tool_done" and reply["tools"]:
                    reply["tools"][-1].update(ok=event["ok"], detail=event["detail"])
                elif event["type"] == "proposal":
                    reply["proposal"] = {"job": event["job"], "summary": event["summary"]}
                elif event["type"] == "error":
                    reply["error"] = event["message"]
                save()
                yield f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"
        except AssistantUnavailable as exc:
            reply["error"] = str(exc)
            save()
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
