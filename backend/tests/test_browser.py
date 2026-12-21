"""The in-browser build (app/browser.py) answers like the HTTP server. Runs under CPython; the same module runs
in Pyodide (frontend/scripts/pyodide-smoke.mjs)."""
import json
from pathlib import Path

import openpyxl
import io
import pytest

from app.browser import ApiError, BrowserApp
from conftest import MUAN_DIR, muan_files, requires_muan

JOB = json.loads((Path(__file__).parent / "fixtures" / "muan_job.json").read_text(encoding="utf-8"))
PARTIAL_EXCAVATION_M = {("사창", 200): 60.4, ("사창", 250): 93.0, ("사창", 300): 48.0,
                        ("둔전", 200): 34.3, ("영해", 250): 4.5}


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    return BrowserApp(tmp_path_factory.mktemp("browser"))


PROGRESS: list = []


@pytest.fixture(scope="module")
def batch(app, tmp_path_factory):
    """Upload the way the worker does: bytes written to temporary files, a progress callback, JSON in and out."""
    incoming = tmp_path_factory.mktemp("incoming")
    pairs = []
    for i, f in enumerate(muan_files(include_lock_files=True)):
        (incoming / str(i)).write_bytes(f.read_bytes())
        pairs.append([str(f.relative_to(MUAN_DIR)).replace("\\", "/"), str(incoming / str(i))])
    out = json.loads(app.upload_json(json.dumps(pairs), lambda done, name: PROGRESS.append((done, name))))
    assert out["status"] == 200
    assert not list(incoming.iterdir()), "temporary copies should be deleted once read"
    return out["data"]


@requires_muan
def test_upload_reports_progress(batch):
    assert [d for d, _ in PROGRESS] == list(range(len(PROGRESS)))
    assert PROGRESS[0][1].endswith(".xlsx") and "/" not in PROGRESS[0][1]


def test_unknown_route_and_method(app):
    with pytest.raises(ApiError) as e:
        app.request("GET", "/api/nothing")
    assert e.value.status == 404
    with pytest.raises(ApiError) as e:
        app.request("PUT", "/api/jobs")
    assert e.value.status == 405


def test_errors_come_back_as_envelope(app):
    out = json.loads(app.request_json("GET", "/api/batches/nope"))
    assert out == {"status": 404, "detail": "업로드 묶음을 찾지 못했어요"}


def test_chat_is_off(app):
    assert app.request("GET", "/api/assistant/status")["enabled"] is False


@requires_muan
def test_upload_parses_nine_and_drops_bytes(app, batch):
    assert [f["status"] for f in batch["files"]].count("parsed") == 9
    assert app.request("GET", "/api/batches")[0]["parsed_count"] == 9
    assert not any(p.is_file() for p in app.work_dir.rglob("*")), "uploaded bytes should not be kept"


@requires_muan
def test_sheet_view(app, batch):
    f = next(f for f in batch["files"] if f["category"] == "연막조사" and f["district"] == "사창")
    idx = next(s["index"] for s in f["sheets"] if s["name"] == "조사결과표")
    body = app.request("GET", f"/api/files/{f['id']}/sheets/{idx}")
    assert body["row_kinds"]["25"]["kind"] == "total"
    assert body["tables"][0]["meta"] == {"처리구역": "몽탄_사창마을"}


@requires_muan
def test_run_matches_prd_values_and_exports(app, batch):
    bid = batch["id"]
    assert app.request("POST", f"/api/batches/{bid}/check", JOB)["blocking"] is False
    res = app.request("POST", f"/api/batches/{bid}/run", json.dumps(JOB))
    assert res["check_status"] == "ok"
    sheet = res["sheets"][0]
    col = sheet["measure_labels"].index("부분굴착(m)")
    got = {(r["district"], r["groups"][0]): r["values"][col] for r in sheet["rows"]}
    assert got == PARTIAL_EXCAVATION_M
    data = app.request("POST", f"/api/batches/{bid}/export", JOB)
    wb = openpyxl.load_workbook(io.BytesIO(data))
    assert wb.sheetnames[0] == "CCTV_관경별공법수량"


def test_bad_spec_is_422(app, batch):
    with pytest.raises(ApiError) as e:
        app.request("POST", f"/api/batches/{batch['id']}/run", {"name": "x", "sheets": "nope"})
    assert e.value.status == 422


def test_jobs_and_aliases_survive_reload(app, tmp_path):
    saved = app.request("POST", "/api/jobs", {"name": "무안", "spec": JOB})
    again = app.request("POST", "/api/jobs", {"name": "무안", "spec": JOB})
    assert saved["id"] == again["id"]
    copy = app.request("POST", f"/api/jobs/{saved['id']}/duplicate")
    assert copy["name"] == "무안 (복사본)"
    with pytest.raises(ApiError) as e:
        app.request("PATCH", f"/api/jobs/{copy['id']}", {"name": "무안"})
    assert e.value.status == 409
    assert app.request("PATCH", f"/api/jobs/{copy['id']}", {"name": "무안2"})["spec"]["name"] == "무안2"
    assert json.loads(app.request("GET", f"/api/jobs/{saved['id']}/download"))["sheets"] == saved["spec"]["sheets"]

    alias = app.request("POST", "/api/aliases", {"kind": "value", "category": "CCTV조사", "sheet": "summary",
                                                 "column": "종합판정", "canonical": "부분굴착(+부분비굴착)",
                                                 "alias": "부분굴착+부분비굴착"})
    assert alias["column_name"] == "종합판정"
    assert app.request("POST", "/api/aliases", {**{k: alias[k] for k in ("kind", "category", "sheet", "canonical",
                                                                          "alias")}, "column": "종합판정"}) == alias
    with pytest.raises(ApiError):
        app.request("POST", "/api/aliases", {"kind": "column", "category": "c", "canonical": "a b", "alias": "ab"})

    fresh = BrowserApp(tmp_path)
    fresh.load_state(app.dump_state())
    assert {j["name"] for j in fresh.request("GET", "/api/jobs")} == {"무안", "무안2"}
    assert fresh.request("GET", "/api/aliases") == [alias]
    fresh.request("DELETE", f"/api/aliases/{alias['id']}")
    assert fresh.request("GET", "/api/aliases") == []


@requires_muan
def test_batch_survives_reload(app, batch, tmp_path):
    fresh = BrowserApp(tmp_path)
    assert fresh.load_batch(app.dump_batch(batch["id"])) == batch["id"]
    assert fresh.request("GET", f"/api/batches/{batch['id']}") == app.request("GET", f"/api/batches/{batch['id']}")
    res = fresh.request("POST", f"/api/batches/{batch['id']}/run", JOB)
    assert res["check_status"] == "ok"
    fresh.drop_batch(batch["id"])
    assert fresh.request("GET", "/api/batches") == []
