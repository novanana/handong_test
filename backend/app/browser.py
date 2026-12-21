"""In-browser build: the same API as main.py, served from Python running in Pyodide (no server, no SQLite).

The screen sends `request(method, path, body)` exactly as it would call the HTTP server, so the frontend needs
only a different transport. Everything is kept in memory; the Web Worker saves `dump_state()` and each
`dump_batch()` to IndexedDB and hands them back on the next visit, so uploaded files never leave the browser.

Runs unchanged under CPython, which is how tests/test_browser.py checks it.
"""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from urllib.parse import parse_qs
from typing import Any, Callable

from pydantic import ValidationError

from . import service
from .classify import load_aliases
from .engine import Job, SourceFile, SpecError, run_job
from .engine.aliases import AliasBook
from .engine.check import check_job
from .engine.drill import drill
from .engine.export import export_job

ALIAS_KINDS = ("sheet", "column", "value")


class ApiError(Exception):
    """Same meaning as an HTTPException on the server: `detail` is shown on screen."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


class BrowserApp:
    def __init__(self, work_dir: str | Path = "/tmp/report"):
        self.work_dir = Path(work_dir)
        self.district_aliases = load_aliases()
        self.batches: dict[str, dict[str, Any]] = {}
        self.files: dict[str, dict[str, Any]] = {}
        self.parsed: dict[str, dict[str, Any]] = {}
        self.grids: dict[str, list] = {}
        self.jobs: dict[str, dict[str, Any]] = {}
        self.aliases: dict[str, dict[str, Any]] = {}
        self.runs: dict[str, dict[str, Any]] = {}
        self.templates: dict[str, dict[str, Any]] = {}  # with "data": the .docx bytes
        self.query: dict[str, str] = {}
        self.routes: list[tuple[str, re.Pattern, Callable]] = [
            ("GET", re.compile(r"/api/health"), lambda b: {"status": "ok"}),
            ("GET", re.compile(r"/api/batches"), lambda b: self.list_batches()),
            ("GET", re.compile(r"/api/batches/(\w+)"), lambda b, i: self.get_batch(i)),
            ("PATCH", re.compile(r"/api/files/(\w+)"), self.patch_file),
            ("GET", re.compile(r"/api/files/(\w+)/sheets/(\d+)"), self.get_sheet),
            ("GET", re.compile(r"/api/batches/(\w+)/schema"),
             lambda b, i: service.build_schema(self._source_files(i))),
            ("POST", re.compile(r"/api/batches/(\w+)/check"), self.check),
            ("POST", re.compile(r"/api/batches/(\w+)/run"), lambda b, i: self._run(i, self._job(b))),
            ("POST", re.compile(r"/api/batches/(\w+)/export"), self.export),
            ("GET", re.compile(r"/api/jobs"), lambda b: self.list_jobs()),
            ("POST", re.compile(r"/api/jobs"), self.save_job),
            ("DELETE", re.compile(r"/api/jobs/(\w+)"), self.delete_job),
            ("PATCH", re.compile(r"/api/jobs/(\w+)"), self.rename_job),
            ("POST", re.compile(r"/api/jobs/(\w+)/duplicate"), self.duplicate_job),
            ("GET", re.compile(r"/api/jobs/(\w+)/download"), self.download_job),
            ("POST", re.compile(r"/api/batches/(\w+)/drill"), self.drill),
            ("POST", re.compile(r"/api/batches/(\w+)/compare"), self.compare),
            ("GET", re.compile(r"/api/runs"), lambda b: self.list_runs()),
            ("DELETE", re.compile(r"/api/runs/(\w+)"), self.delete_run),
            ("GET", re.compile(r"/api/templates"), lambda b: self.list_templates()),
            ("POST", re.compile(r"/api/templates"), self.add_template),
            ("DELETE", re.compile(r"/api/templates/(\w+)"), self.delete_template),
            ("POST", re.compile(r"/api/batches/(\w+)/report/check"), self.check_report),
            ("POST", re.compile(r"/api/batches/(\w+)/report"), self.report),
            ("POST", re.compile(r"/api/batches/(\w+)/report/sample"), self.sample_report),
            ("GET", re.compile(r"/api/backup"), lambda b: self.backup()),
            ("POST", re.compile(r"/api/backup"), self.restore),
            ("GET", re.compile(r"/api/aliases"), lambda b: self.list_aliases()),
            ("POST", re.compile(r"/api/aliases"), self.add_alias),
            ("DELETE", re.compile(r"/api/aliases/(\w+)"), self.delete_alias),
            ("GET", re.compile(r"/api/assistant/status"), lambda b: {
                "enabled": False, "available": False, "model": "",
                "message": "웹 버전에는 AI 채팅이 없어요."}),
        ]

    # ------------------------------------------------------------ transport

    def request(self, method: str, path: str, body: Any = None) -> Any:
        """Returns a JSON-able value, or bytes for downloads. Raises ApiError like the server's error replies."""
        path, _, query = path.partition("?")
        self.query = {k: v[-1] for k, v in parse_qs(query).items()}
        if isinstance(body, str):
            body = json.loads(body) if body else None
        allowed = False
        for m, pattern, handler in self.routes:
            match = pattern.fullmatch(path)
            if not match:
                continue
            allowed = True
            if m == method.upper():
                return handler(body, *match.groups())
        raise ApiError(405 if allowed else 404, "지원하지 않는 요청이에요")

    def request_json(self, method: str, path: str, body: str | None = None) -> str:
        """For the worker: one JSON string in, one JSON envelope out ({status, data} or {status, detail})."""
        try:
            data = self.request(method, path, body)
        except ApiError as exc:
            return json.dumps({"status": exc.status, "detail": exc.detail}, ensure_ascii=False)
        if isinstance(data, (bytes, bytearray)):
            raise TypeError("binary replies go through request() directly")
        return json.dumps({"status": 200, "data": data}, ensure_ascii=False, default=str)

    def upload_json(self, pairs_json: str, progress: Callable[[int, str], Any] | None = None) -> str:
        """For the worker: pairs_json is [[relative path, path of the bytes in the virtual file system], ...]."""
        try:
            data = self.upload([(rel, Path(p)) for rel, p in json.loads(pairs_json)], progress)
        except ApiError as exc:
            return json.dumps({"status": exc.status, "detail": exc.detail}, ensure_ascii=False)
        return json.dumps({"status": 200, "data": data}, ensure_ascii=False, default=str)

    # ------------------------------------------------------------ persistence (the worker keeps these in IndexedDB)

    def dump_state(self) -> str:
        return json.dumps({"jobs": list(self.jobs.values()), "aliases": list(self.aliases.values()),
                           "runs": list(self.runs.values()),
                           "templates": [{**service.template_meta(t), "data": base64.b64encode(t["data"]).decode()}
                                         for t in self.templates.values()]}, ensure_ascii=False, default=str)

    def load_state(self, text: str) -> None:
        state = json.loads(text) if text else {}
        self.jobs = {j["id"]: j for j in state.get("jobs", [])}
        self.aliases = {a["id"]: a for a in state.get("aliases", [])}
        self.runs = {r["id"]: r for r in state.get("runs", [])}
        self.templates = {t["id"]: {**t, "data": base64.b64decode(t["data"])} for t in state.get("templates", [])}

    def dump_batch(self, batch_id: str) -> str:
        batch = self.batches[batch_id]
        ids = [f["id"] for f in self.files.values() if f["batch_id"] == batch_id]
        return json.dumps({
            "batch": batch,
            "files": [self.files[i] for i in ids],
            "parsed": {i: self.parsed[i] for i in ids if i in self.parsed},
            "grids": {i: self.grids[i] for i in ids if i in self.grids},
        }, ensure_ascii=False, default=str)

    def load_batch(self, text: str) -> str:
        saved = json.loads(text)
        batch = saved["batch"]
        self.batches[batch["id"]] = batch
        for f in saved["files"]:
            self.files[f["id"]] = f
        self.parsed.update(saved["parsed"])
        self.grids.update(saved["grids"])
        return batch["id"]

    def batch_of(self, file_id: str) -> str | None:
        return self.files.get(file_id, {}).get("batch_id")

    def drop_batch(self, batch_id: str) -> None:
        self.batches.pop(batch_id, None)
        for file_id in [f["id"] for f in self.files.values() if f["batch_id"] == batch_id]:
            self.files.pop(file_id, None)
            self.parsed.pop(file_id, None)
            self.grids.pop(file_id, None)

    # ------------------------------------------------------------ upload and sheets

    def upload(self, items: list[tuple[str, bytes | str | Path]],
               progress: Callable[[int, str], Any] | None = None) -> dict[str, Any]:
        """items: (relative path, file bytes or a path to read them from; the path is deleted once read).

        The bytes are parsed then dropped; only the parse results stay. `progress(done, file name)` is called
        before each file so the screen can say which one is being read.
        """
        if len(items) > service.MAX_FILES_PER_BATCH * 2:
            raise ApiError(400, f"한 번에 올릴 수 있는 파일은 {service.MAX_FILES_PER_BATCH}개예요")
        batch_id = service.new_id()
        self.batches[batch_id] = {"id": batch_id, "created_at": service.now()}
        ingest = service.BatchIngest(self.district_aliases)
        for done, (rel_path, data) in enumerate(items):
            if progress is not None:
                progress(done, str(rel_path).replace("\\", "/").rsplit("/", 1)[-1])
            if isinstance(data, (str, Path)):
                source = Path(data)
                data = source.read_bytes()
                source.unlink(missing_ok=True)
            file_id = service.new_id()
            record, result, grids = ingest.add(rel_path, bytes(data), self.work_dir / batch_id / file_id)
            stored = record.pop("stored_path", None)
            if stored:
                Path(stored).unlink(missing_ok=True)  # keep memory down: the parse result is all we need
            if result is not None:
                # same shape the server reads back from its JSON files (int keys become strings, dates text)
                self.parsed[file_id] = json.loads(json.dumps(result, ensure_ascii=False, default=str))
                self.grids[file_id] = json.loads(json.dumps(grids, ensure_ascii=False, default=str))
            self.files[file_id] = {"id": file_id, "batch_id": batch_id, **record, "created_at": service.now()}
        return self.get_batch(batch_id)

    def list_batches(self) -> list[dict[str, Any]]:
        out = []
        for b in self.batches.values():
            files = [f for f in self.files.values() if f["batch_id"] == b["id"]]
            out.append({**b, "file_count": len(files), "parsed_count": sum(f["status"] == "parsed" for f in files)})
        return sorted(out, key=lambda b: b["created_at"], reverse=True)

    def get_batch(self, batch_id: str) -> dict[str, Any]:
        if batch_id not in self.batches:
            raise ApiError(404, "업로드 묶음을 찾지 못했어요")
        files = sorted((f for f in self.files.values() if f["batch_id"] == batch_id),
                       key=lambda f: (f["category"] or "", f["district"] or "", f["name"]))
        return {**self.batches[batch_id], "files": [service.file_out(f, self.parsed.get(f["id"])) for f in files]}

    def _file(self, file_id: str) -> dict[str, Any]:
        if file_id not in self.files:
            raise ApiError(404, "파일을 찾지 못했어요")
        return self.files[file_id]

    def patch_file(self, body: dict[str, Any] | None, file_id: str) -> dict[str, Any]:
        f = self._file(file_id)
        body = body or {}
        if body.get("district") is not None:
            f.update(district=body["district"], district_source="사용자 지정", warning=None)
        if body.get("category") is not None:
            f["category"] = body["category"]
        return service.file_out(f, self.parsed.get(file_id))

    def get_sheet(self, body: Any, file_id: str, sheet_index: str) -> dict[str, Any]:
        if file_id not in self.parsed:
            raise ApiError(404, "분석 결과가 없는 파일이에요")
        try:
            max_rows = int(self.query.get("max_rows", 300))
            return service.sheet_view(file_id, self.parsed[file_id], self.grids[file_id], int(sheet_index), max_rows)
        except service.NotFound as exc:
            raise ApiError(404, str(exc)) from exc

    # ------------------------------------------------------------ 집계

    def _source_files(self, batch_id: str) -> list[SourceFile]:
        if batch_id not in self.batches:
            raise ApiError(404, "업로드 묶음을 찾지 못했어요")
        rows = sorted((f for f in self.files.values() if f["batch_id"] == batch_id and f["status"] == "parsed"),
                      key=lambda f: f["name"])
        return [SourceFile(f["id"], f["name"], f["district"], f["category"], self.parsed[f["id"]]) for f in rows]

    @staticmethod
    def _job(body: Any) -> Job:
        try:
            return Job.model_validate(body)
        except ValidationError as exc:
            raise ApiError(422, f"작업 명세가 올바르지 않아요: {exc.errors()[0]['msg']}") from exc

    def _book(self) -> AliasBook:
        return AliasBook.from_rows(self.aliases.values())

    def _run(self, batch_id: str, job: Job) -> dict[str, Any]:
        try:
            return run_job(job, self._source_files(batch_id), list(self.district_aliases["districts"]), self._book())
        except SpecError as exc:
            raise ApiError(422, str(exc)) from exc

    def check(self, body: Any, batch_id: str) -> dict[str, Any]:
        issues = check_job(self._job(body), self._source_files(batch_id), self._book())
        return {"issues": issues, "blocking": any(i["level"] == "error" for i in issues)}

    def export(self, body: Any, batch_id: str) -> bytes:
        """Downloading saves the run (실행 이력); a second download of the same job and upload replaces it."""
        job = self._job(body)
        result = self._run(batch_id, job)
        data = export_job(job, result)
        for old in [r["id"] for r in self.runs.values() if r["job_name"] == job.name and r["batch_id"] == batch_id]:
            del self.runs[old]
        run = service.make_run(job.name, self.batches[batch_id], result)
        self.runs[run["id"]] = run
        return data

    # ------------------------------------------------------------ 근거 추적·실행 이력

    def drill(self, body: Any, batch_id: str) -> dict[str, Any]:
        body = body or {}
        try:
            return drill(self._job(body.get("job")), self._source_files(batch_id), int(body.get("sheet_index", 0)),
                         int(body.get("measure_index", 0)), body.get("scope") or "row", body.get("district"),
                         body.get("groups"), self._book())
        except SpecError as exc:
            raise ApiError(422, str(exc)) from exc

    def list_runs(self) -> list[dict[str, Any]]:
        job = self.query.get("job")
        runs = [r for r in self.runs.values() if job is None or r["job_name"] == job]
        return [service.run_meta(r) for r in sorted(runs, key=lambda r: r["ran_at"], reverse=True)]

    def delete_run(self, body: Any, run_id: str) -> dict[str, str]:
        self.runs.pop(run_id, None)
        return {"status": "deleted"}

    def compare(self, body: Any, batch_id: str) -> dict[str, Any]:
        body = body or {}
        job = self._job(body.get("job"))
        try:
            base = service.pick_base(list(self.runs.values()), job.name, batch_id, body.get("run_id"))
        except service.NotFound as exc:
            raise ApiError(404, str(exc)) from exc
        return service.comparison(self._run(batch_id, job), base)

    # ------------------------------------------------------------ 작업

    def list_jobs(self) -> list[dict[str, Any]]:
        return sorted(self.jobs.values(), key=lambda j: j["updated_at"], reverse=True)

    def _job_row(self, job_id: str) -> dict[str, Any]:
        if job_id not in self.jobs:
            raise ApiError(404, "작업을 찾지 못했어요")
        return self.jobs[job_id]

    def save_job(self, body: Any) -> dict[str, Any]:
        """Save by name: saving again under the same name replaces the earlier version."""
        body = body or {}
        name = body.get("name") or ""
        spec = self._job(body.get("spec")).model_copy(update={"name": name})
        job_id = next((j["id"] for j in self.jobs.values() if j["name"] == name), None) or service.new_id()
        self.jobs[job_id] = {"id": job_id, "name": name, "spec": spec.model_dump(), "updated_at": service.now()}
        return self.jobs[job_id]

    def delete_job(self, body: Any, job_id: str) -> dict[str, str]:
        self.jobs.pop(job_id, None)
        return {"status": "deleted"}

    def rename_job(self, body: Any, job_id: str) -> dict[str, Any]:
        row = self._job_row(job_id)
        name = str((body or {}).get("name") or "").strip()
        if not name:
            raise ApiError(400, "이름을 입력해 주세요")
        if any(j["name"] == name and j["id"] != job_id for j in self.jobs.values()):
            raise ApiError(409, f"'{name}' 이름의 작업이 이미 있어요")
        row.update(name=name, spec={**row["spec"], "name": name}, updated_at=service.now())
        return row

    def duplicate_job(self, body: Any, job_id: str) -> dict[str, Any]:
        row = self._job_row(job_id)
        taken = {j["name"] for j in self.jobs.values()}
        n, name = 1, f"{row['name']} (복사본)"
        while name in taken:
            n += 1
            name = f"{row['name']} (복사본 {n})"
        return self.save_job({"name": name, "spec": row["spec"]})

    def download_job(self, body: Any, job_id: str) -> bytes:
        return json.dumps(self._job_row(job_id)["spec"], ensure_ascii=False, indent=2).encode("utf-8")

    # ------------------------------------------------------------ 별칭 사전

    def list_aliases(self) -> list[dict[str, Any]]:
        return sorted(self.aliases.values(), key=lambda a: a["created_at"], reverse=True)

    def add_alias(self, body: Any) -> dict[str, Any]:
        body = body or {}
        kind = body.get("kind")
        if kind not in ALIAS_KINDS or not body.get("category") or not body.get("canonical") or not body.get("alias"):
            raise ApiError(422, "별칭 정보가 모자라요")
        problem = service.alias_problem(body["canonical"], body["alias"])
        if problem:
            raise ApiError(400, problem)
        row = {"kind": kind, "category": body["category"],
               "sheet": "" if kind == "sheet" else body.get("sheet") or "",
               "column_name": (body.get("column") or "") if kind == "value" else "",
               "canonical": body["canonical"], "alias": body["alias"]}
        for existing in self.aliases.values():
            if all(existing[k] == v for k, v in row.items()):
                return existing
        alias_id = service.new_id()
        self.aliases[alias_id] = {"id": alias_id, **row, "created_at": service.now()}
        return self.aliases[alias_id]

    def delete_alias(self, body: Any, alias_id: str) -> dict[str, str]:
        self.aliases.pop(alias_id, None)
        return {"status": "deleted"}

    # ------------------------------------------------------------ 보고서 양식·백업

    def list_templates(self) -> list[dict[str, Any]]:
        return [service.template_meta(t) for t in sorted(self.templates.values(), key=lambda t: t["created_at"],
                                                          reverse=True)]

    def add_template(self, body: Any) -> dict[str, Any]:
        body = body or {}
        try:
            data = base64.b64decode(body.get("data") or "")
            t = service.make_template(body.get("name") or "", data)
        except service.BadInput as exc:
            raise ApiError(400, str(exc)) from exc
        except ValueError as exc:
            raise ApiError(400, "파일을 읽지 못했어요") from exc
        self.templates[t["id"]] = {**t, "data": data}
        return t

    def delete_template(self, body: Any, template_id: str) -> dict[str, str]:
        self.templates.pop(template_id, None)
        return {"status": "deleted"}

    def _report_inputs(self, body: Any, batch_id: str):
        body = body or {}
        job = self._job(body.get("job"))
        result = self._run(batch_id, job)
        try:
            base = service.pick_compare(list(self.runs.values()), job.name, batch_id, body.get("compare", "auto"))
        except service.NotFound as exc:
            raise ApiError(404, str(exc)) from exc
        template = None
        if body.get("template_id"):
            if body["template_id"] not in self.templates:
                raise ApiError(404, "양식을 찾지 못했어요")
            template = self.templates[body["template_id"]]["data"]
        return job, (result, self.batches[batch_id], base, template)

    def check_report(self, body: Any, batch_id: str) -> dict[str, Any]:
        job, args = self._report_inputs(body, batch_id)
        return service.check_report(job.name, *args)

    def report(self, body: Any, batch_id: str) -> bytes:
        job, args = self._report_inputs(body, batch_id)
        return service.build_report(job.name, *args)[0]

    def sample_report(self, body: Any, batch_id: str) -> bytes:
        from .engine.report import sample_template

        job = self._job((body or {}).get("job"))
        return sample_template(job.name, self._run(batch_id, job), with_change=True)

    def backup(self) -> dict[str, Any]:
        return service.make_backup(self.list_jobs(), self.list_aliases(), list(self.runs.values()),
                                   list(self.templates.values()))

    def restore(self, body: Any) -> dict[str, int]:
        try:
            data = service.read_backup(body)
        except service.BadInput as exc:
            raise ApiError(400, str(exc)) from exc
        for j in data["jobs"]:
            for other in [o["id"] for o in self.jobs.values() if o["name"] == j["name"] and o["id"] != j["id"]]:
                del self.jobs[other]  # one job per name, as on the server
            self.jobs[j["id"]] = j
        for a in data["aliases"]:
            key = tuple(a[k] for k in ("kind", "category", "sheet", "column_name", "canonical", "alias"))
            if not any(tuple(x[k] for k in ("kind", "category", "sheet", "column_name", "canonical", "alias")) == key
                       for x in self.aliases.values()):
                self.aliases[a["id"]] = a
        for r in data["runs"]:
            self.runs[r["id"]] = r
        for t in data["templates"]:
            self.templates[t["id"]] = t
        return {k: len(v) for k, v in data.items()}
