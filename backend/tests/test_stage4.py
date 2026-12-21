"""Stage 4: 근거 추적 (drill-down), 실행 이력·전기 대비, charts. Each API test runs against the FastAPI server and
the in-browser build, which must answer the same."""
import copy
import io
import json
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.browser import ApiError, BrowserApp
from app.engine.history import compact, compare
from app.main import app as server_app
from conftest import MUAN_DIR, muan_files, requires_muan

JOB = json.loads((Path(__file__).parent / "fixtures" / "muan_job.json").read_text(encoding="utf-8"))
JOB["name"] = "무안 4단계 테스트"


class Server:
    def __init__(self):
        self.client = TestClient(server_app)
        self.client.__enter__()

    def upload(self, files):
        res = self.client.post("/api/batches", files=[("files", (f.name, f.read_bytes())) for f in files],
                               data={"paths": [str(f.relative_to(MUAN_DIR)).replace("\\", "/") for f in files]})
        return res.json()

    def call(self, method, path, body=None):
        res = self.client.request(method, path, json=body)
        if res.status_code != 200:
            raise ApiError(res.status_code, res.json().get("detail"))
        return res.content if "spreadsheet" in res.headers.get("content-type", "") else res.json()


class Browser:
    def __init__(self, tmp):
        self.app = BrowserApp(tmp)

    def upload(self, files):
        return self.app.upload([(str(f.relative_to(MUAN_DIR)).replace("\\", "/"), f.read_bytes()) for f in files])

    def call(self, method, path, body=None):
        return self.app.request(method, path, body)


@pytest.fixture(scope="module", params=["server", "browser"])
def api(request, tmp_path_factory):
    return Server() if request.param == "server" else Browser(tmp_path_factory.mktemp("b4"))


@pytest.fixture(scope="module")
def batch(api):
    return api.upload(muan_files())


def drill(api, batch, **kw):
    return api.call("POST", f"/api/batches/{batch['id']}/drill", {"job": JOB, "sheet_index": 0, **kw})


def measure(label):
    return [m.get("label") or m.get("column") for m in JOB["sheets"][0]["measures"]].index(label)


# ---------------------------------------------------------------- 근거 추적


@requires_muan
def test_drill_cell_lists_the_rows_behind_the_number(api, batch):
    out = drill(api, batch, measure_index=measure("부분굴착(m)"), scope="row", district="사창", groups=[200])
    assert out["result"] == pytest.approx(60.4)
    assert sum(r["value"] for r in out["rows"]) == pytest.approx(60.4)
    count = drill(api, batch, measure_index=0, scope="row", district="사창", groups=[200])
    assert count["result"] == len(count["rows"]) == 7  # 관로수
    row = count["rows"][0]
    assert row["sheet"] == "summary" and row["groups"] == [200] and row["filters"][0].startswith("부분굴착")
    sheet = api.call("GET", f"/api/files/{row['file_id']}/sheets/{row['sheet_index']}")
    assert sheet["name"] == "summary"


@requires_muan
def test_drill_subtotal_and_total(api, batch):
    i = measure("부분굴착(m)")
    assert drill(api, batch, measure_index=i, scope="district", district="사창")["result"] == pytest.approx(201.4)
    total = drill(api, batch, measure_index=i, scope="total")
    assert total["result"] == pytest.approx(240.2)
    assert {r["district"] for r in total["rows"]} == {"사창", "둔전", "영해"}


@requires_muan
def test_drill_refuses_list_sheets_which_carry_their_location(api, batch):
    with pytest.raises(ApiError) as e:
        api.call("POST", f"/api/batches/{batch['id']}/drill", {"job": JOB, "sheet_index": 1, "measure_index": 0})
    assert e.value.status == 422
    listing = api.call("POST", f"/api/batches/{batch['id']}/run", JOB)["sheets"][1]
    first = listing["rows"][0]
    sheet = api.call("GET", f"/api/files/{first['file_id']}/sheets/{first['sheet_index']}?max_rows=400")
    assert sheet["name"] == "summary" and sheet["row_kinds"][str(first["row"])]["kind"] == "data"


# ---------------------------------------------------------------- 실행 이력·전기 대비


@requires_muan
def test_download_saves_a_run_and_next_upload_compares_with_it(api, batch):
    assert api.call("POST", f"/api/batches/{batch['id']}/compare", {"job": JOB})["base"] is None
    api.call("POST", f"/api/batches/{batch['id']}/export", JOB)
    api.call("POST", f"/api/batches/{batch['id']}/export", JOB)  # a re-download replaces, not adds
    runs = api.call("GET", f"/api/runs?job={JOB['name']}")
    assert len(runs) == 1 and runs[0]["batch_id"] == batch["id"] and "result" not in runs[0]
    # the same upload never compares with itself
    assert api.call("POST", f"/api/batches/{batch['id']}/compare", {"job": JOB})["base"] is None

    again = api.upload(muan_files())
    cmp = api.call("POST", f"/api/batches/{again['id']}/compare", {"job": JOB})
    assert cmp["base"]["id"] == runs[0]["id"]
    assert [s["title"] for s in cmp["sheets"]] == [s["title"] for s in JOB["sheets"]]
    for s in cmp["sheets"]:
        assert s["comparable"] and not s["gone"]
        assert all(r["status"] == "same" for r in s["rows"])
    api.call("DELETE", f"/api/runs/{runs[0]['id']}")
    assert api.call("GET", f"/api/runs?job={JOB['name']}") == []


def _sheet(rows, labels=("부분굴착(m)", "관로수")):
    return {"title": "A", "kind": "aggregate", "group_labels": ["관경"], "measure_labels": list(labels),
            "rows": [{"district": d, "groups": [g], "values": v} for d, g, v in rows], "files": [],
            "check_status": "ok"}


def test_compare_reports_changes_new_and_gone_rows():
    base = {"sheets": [_sheet([("사창", 200, [60.4, 7]), ("사창", 250, [93, 8]), ("영해", 250, [4.5, 1])])]}
    cur = {"sheets": [_sheet([("사창", 200, [60.4, 7]), ("사창", 250, [100.5, 9]), ("둔전", 200, [34.3, 5])])]}
    s = compare(cur, compact(base))[0]
    assert [r["status"] for r in s["rows"]] == ["same", "changed", "new"]
    assert s["rows"][1]["deltas"] == [7.5, 1]
    assert [(g["district"], g["groups"]) for g in s["gone"]] == [("영해", [250])]
    assert s["totals"]["delta"] == [pytest.approx(195.2 - 157.9), 5]


def test_compare_matches_measures_by_label_and_sheets_by_title():
    base = {"sheets": [_sheet([("사창", 200, [7, 60.4])], labels=("관로수", "부분굴착(m)"))]}
    cur = {"sheets": [_sheet([("사창", 200, [61.4, 7])]), {**_sheet([]), "title": "새 시트"}]}
    first, second = compare(cur, base)
    assert first["rows"][0]["deltas"] == [1, 0]
    assert not second["comparable"]


@requires_muan
def test_runs_survive_browser_reload(tmp_path):
    b = Browser(tmp_path / "a")
    up = b.upload(muan_files())
    b.call("POST", f"/api/batches/{up['id']}/export", JOB)
    fresh = BrowserApp(tmp_path / "b")
    fresh.load_state(b.app.dump_state())
    assert len(fresh.request("GET", "/api/runs")) == 1


# ---------------------------------------------------------------- 차트


@requires_muan
def test_chart_in_result_and_exported_sheet(api, batch):
    job = copy.deepcopy(JOB)
    job["name"] = "차트 테스트"
    job["sheets"][0]["chart"] = {"type": "bar", "measures": [measure("부분굴착(m)"), 99]}
    res = api.call("POST", f"/api/batches/{batch['id']}/run", job)
    assert res["sheets"][0]["chart"] == {"type": "bar", "measures": [measure("부분굴착(m)")]}
    assert res["sheets"][2].get("chart") is None
    wb = openpyxl.load_workbook(io.BytesIO(api.call("POST", f"/api/batches/{batch['id']}/export", job)))
    ws = wb.worksheets[0]
    assert len(ws._charts) == 1 and len(wb.worksheets[2]._charts) == 0
    header = [c.value for c in ws[4]]
    col = header.index("항목")
    assert header[col + 1] == "부분굴착(m)"
    names = [ws.cell(r, col + 1).value for r in range(5, 10)]
    assert names == ["사창 200", "사창 250", "사창 300", "둔전 200", "영해 250"]
    line = copy.deepcopy(job)
    line["sheets"][0]["chart"] = {"type": "line"}
    wb = openpyxl.load_workbook(io.BytesIO(api.call("POST", f"/api/batches/{batch['id']}/export", line)))
    assert type(wb.worksheets[0]._charts[0]).__name__ == "LineChart"
