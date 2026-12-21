"""HTTP API: upload survey files, parse them, and show how each sheet was understood."""
from __future__ import annotations

import base64
import json
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

from . import config, db, service
from .assistant import AssistantUnavailable, chat_turn, get_client
from .classify import load_aliases
from .engine import Job, SourceFile, SpecError, run_job
from .engine.aliases import AliasBook
from .engine.check import check_job
from .engine.drill import drill
from .engine.export import export_job


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init()
    yield


app = FastAPI(title="업무자료 자동 집계 API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])


_now = service.now
_new_id = service.new_id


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


def _file_out(row: dict[str, Any]) -> dict[str, Any]:
    return service.file_out(row, _load_parsed(row["id"]) if row["status"] == "parsed" else None)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/batches")
def create_batch(files: list[UploadFile] = File(...), paths: list[str] | None = Form(None)) -> dict[str, Any]:
    if len(files) > service.MAX_FILES_PER_BATCH * 2:
        raise HTTPException(400, f"한 번에 올릴 수 있는 파일은 {service.MAX_FILES_PER_BATCH}개예요")
    batch_id = _new_id()
    db.execute("INSERT INTO batches (id, created_at) VALUES (?, ?)", batch_id, _now())
    config.PARSED_DIR.mkdir(parents=True, exist_ok=True)
    ingest = service.BatchIngest(load_aliases())

    for i, upload in enumerate(files):
        file_id = _new_id()
        rel_path = (paths[i] if paths and i < len(paths) and paths[i] else upload.filename) or "unnamed"
        record, result, grids = ingest.add(rel_path, upload.file.read(), config.UPLOAD_DIR / batch_id / file_id)
        if result is not None:
            _parsed_path(file_id).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            _grid_path(file_id).write_text(json.dumps(grids, ensure_ascii=False), encoding="utf-8")
        record = {"id": file_id, "batch_id": batch_id, "stored_path": None, **record, "created_at": _now()}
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
    try:
        return service.sheet_view(file_id, _load_parsed(file_id), _load_grids(file_id), sheet_index, max_rows)
    except service.NotFound as exc:
        raise HTTPException(404, str(exc)) from exc


# ---------------------------------------------------------------- stage 2: 집계


def _source_files(batch_id: str) -> list[SourceFile]:
    if not db.rows("SELECT id FROM batches WHERE id = ?", batch_id):
        raise HTTPException(404, "업로드 묶음을 찾지 못했어요")
    rows = db.rows("SELECT * FROM files WHERE batch_id = ? AND status = 'parsed' ORDER BY name", batch_id)
    return [SourceFile(r["id"], r["name"], r["district"], r["category"], _load_parsed(r["id"])) for r in rows]


@app.get("/api/batches/{batch_id}/schema")
def batch_schema(batch_id: str) -> dict[str, Any]:
    """Categories → sheets → tables → columns, merged over the files of each category."""
    return service.build_schema(_source_files(batch_id))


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
    result = _run(batch_id, job)
    data = export_job(job, result)
    _save_run(batch_id, job, result)
    filename = f"{job.name or '집계'}.xlsx"
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=\"export.xlsx\"; filename*=UTF-8''{quote(filename)}"},
    )


# ---------------------------------------------------------------- stage 4: 근거 추적·실행 이력


class DrillIn(BaseModel):
    job: Job
    sheet_index: int
    measure_index: int
    scope: Literal["row", "district", "total"] = "row"
    district: str | None = None
    groups: list[Any] | None = None


@app.post("/api/batches/{batch_id}/drill")
def drill_batch_job(batch_id: str, body: DrillIn) -> dict[str, Any]:
    """근거 추적: the source rows behind one number of an aggregate sheet."""
    try:
        return drill(body.job, _source_files(batch_id), body.sheet_index, body.measure_index, body.scope,
                     body.district, body.groups, _alias_book())
    except SpecError as exc:
        raise HTTPException(422, str(exc)) from exc


def _runs(job_name: str | None = None) -> list[dict[str, Any]]:
    sql, params = "SELECT * FROM runs", ()
    if job_name is not None:
        sql, params = sql + " WHERE job_name = ?", (job_name,)
    rows = db.rows(sql + " ORDER BY ran_at DESC", *params)
    return [{**r, "sheet_titles": json.loads(r["sheet_titles"]), "result": json.loads(r["result"])} for r in rows]


def _save_run(batch_id: str, job: Job, result: dict[str, Any]) -> dict[str, Any]:
    batch = db.rows("SELECT * FROM batches WHERE id = ?", batch_id)[0]
    run = service.make_run(job.name, batch, result)
    db.execute("DELETE FROM runs WHERE job_name = ? AND batch_id = ?", job.name, batch_id)
    db.execute("INSERT INTO runs (id, job_name, batch_id, batch_created_at, ran_at, check_status, sheet_titles,"
               " result) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", run["id"], run["job_name"], run["batch_id"],
               run["batch_created_at"], run["ran_at"], run["check_status"],
               json.dumps(run["sheet_titles"], ensure_ascii=False),
               json.dumps(run["result"], ensure_ascii=False, default=str))
    return run


@app.get("/api/runs")
def list_runs(job: str | None = None) -> list[dict[str, Any]]:
    return [service.run_meta(r) for r in _runs(job)]


@app.delete("/api/runs/{run_id}")
def delete_run(run_id: str) -> dict[str, str]:
    db.execute("DELETE FROM runs WHERE id = ?", run_id)
    return {"status": "deleted"}


class CompareIn(BaseModel):
    job: Job
    run_id: str | None = None


@app.post("/api/batches/{batch_id}/compare")
def compare_batch_job(batch_id: str, body: CompareIn) -> dict[str, Any]:
    """전기 대비: this upload's result vs a saved run (default: the newest run of the same job on another upload)."""
    try:
        base = service.pick_base(_runs(), body.job.name, batch_id, body.run_id)
    except service.NotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    return service.comparison(_run(batch_id, body.job), base)


# ---------------------------------------------------------------- stage 5: 보고서 양식·백업

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _templates(with_data: bool = False) -> list[dict[str, Any]]:
    cols = "*" if with_data else "id, name, size, created_at, marks"
    rows = db.rows(f"SELECT {cols} FROM templates ORDER BY created_at DESC")
    return [{**r, "marks": json.loads(r["marks"])} for r in rows]


def _insert_template(t: dict[str, Any]) -> None:
    db.execute("INSERT OR REPLACE INTO templates (id, name, size, created_at, marks, data) VALUES (?, ?, ?, ?, ?, ?)",
               t["id"], t["name"], t["size"], t["created_at"], json.dumps(t["marks"], ensure_ascii=False), t["data"])


class TemplateIn(BaseModel):
    name: str
    data: str  # base64 of the .docx


@app.get("/api/templates")
def list_templates() -> list[dict[str, Any]]:
    return _templates()


@app.post("/api/templates")
def add_template(body: TemplateIn) -> dict[str, Any]:
    try:
        data = base64.b64decode(body.data)
        t = service.make_template(body.name, data)
    except (ValueError, service.BadInput) as exc:
        raise HTTPException(400, str(exc) if isinstance(exc, service.BadInput) else "파일을 읽지 못했어요") from exc
    _insert_template({**t, "data": data})
    return t


@app.delete("/api/templates/{template_id}")
def delete_template(template_id: str) -> dict[str, str]:
    db.execute("DELETE FROM templates WHERE id = ?", template_id)
    return {"status": "deleted"}


class ReportIn(BaseModel):
    job: Job
    template_id: str | None = None  # None: the example template for this job
    compare: str | None = "auto"    # auto | none | a run id (for .증감 / .직전 marks)


def _report_inputs(batch_id: str, body: ReportIn):
    result = _run(batch_id, body.job)
    batch = db.rows("SELECT * FROM batches WHERE id = ?", batch_id)[0]
    try:
        base = service.pick_compare(_runs(), body.job.name, batch_id, body.compare)
    except service.NotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    template = None
    if body.template_id:
        found = db.rows("SELECT data FROM templates WHERE id = ?", body.template_id)
        if not found:
            raise HTTPException(404, "양식을 찾지 못했어요")
        template = found[0]["data"]
    return result, batch, base, template


@app.post("/api/batches/{batch_id}/report/check")
def check_batch_report(batch_id: str, body: ReportIn) -> dict[str, Any]:
    """보고서 점검: which marks of the template find a value, plus every name a template can use."""
    return service.check_report(body.job.name, *_report_inputs(batch_id, body))


@app.post("/api/batches/{batch_id}/report")
def report_batch_job(batch_id: str, body: ReportIn) -> Response:
    data, _ = service.build_report(body.job.name, *_report_inputs(batch_id, body))
    filename = f"{body.job.name or '보고서'}.docx"
    return Response(data, media_type=DOCX, headers={
        "Content-Disposition": f"attachment; filename=\"report.docx\"; filename*=UTF-8''{quote(filename)}"})


@app.post("/api/batches/{batch_id}/report/sample")
def sample_batch_report(batch_id: str, body: ReportIn) -> Response:
    """예시 양식: marks for this job's sheets, unfilled, for the user to edit in Word."""
    from .engine.report import sample_template

    data = sample_template(body.job.name, _run(batch_id, body.job), with_change=True)
    filename = f"{body.job.name or '보고서'} 양식.docx"
    return Response(data, media_type=DOCX, headers={
        "Content-Disposition": f"attachment; filename=\"template.docx\"; filename*=UTF-8''{quote(filename)}"})


@app.get("/api/backup")
def get_backup() -> dict[str, Any]:
    return service.make_backup(list_jobs(), list_aliases(), _runs(), _templates(with_data=True))


@app.post("/api/backup")
def restore_backup(body: dict[str, Any]) -> dict[str, int]:
    """Adds what the file has; items with the same id are replaced, others are kept."""
    try:
        data = service.read_backup(body)
    except service.BadInput as exc:
        raise HTTPException(400, str(exc)) from exc
    for j in data["jobs"]:
        db.execute("DELETE FROM jobs WHERE name = ? AND id != ?", j["name"], j["id"])
        db.execute("INSERT OR REPLACE INTO jobs (id, name, spec, updated_at) VALUES (?, ?, ?, ?)",
                   j["id"], j["name"], json.dumps(j["spec"], ensure_ascii=False), j["updated_at"])
    for a in data["aliases"]:
        db.execute("INSERT OR IGNORE INTO aliases (id, kind, category, sheet, column_name, canonical, alias, created_at)"
                   " VALUES (?, ?, ?, ?, ?, ?, ?, ?)", a["id"], a["kind"], a["category"], a["sheet"],
                   a["column_name"], a["canonical"], a["alias"], a["created_at"])
    for r in data["runs"]:
        db.execute("INSERT OR REPLACE INTO runs (id, job_name, batch_id, batch_created_at, ran_at, check_status,"
                   " sheet_titles, result) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", r["id"], r["job_name"], r["batch_id"],
                   r["batch_created_at"], r["ran_at"], r["check_status"],
                   json.dumps(r["sheet_titles"], ensure_ascii=False), json.dumps(r["result"], ensure_ascii=False))
    for t in data["templates"]:
        _insert_template(t)
    return {k: len(v) for k, v in data.items()}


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
    problem = service.alias_problem(body.canonical, body.alias)
    if problem:
        raise HTTPException(400, problem)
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
