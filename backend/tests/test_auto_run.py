"""자동 집계 조건: a saved job marked auto_run keeps the mark (save, list, backup) and runs on a new upload.
The example is the one asked for: "조건A: 업로드한 파일의 summary 시트의 합계만 집계한다"."""
import pytest

from app.browser import BrowserApp
from conftest import muan_files, requires_muan
from test_stage4 import Browser, Server

CONDITION_A = {
    "name": "조건A",
    "auto_run": True,
    "sheets": [{"title": "조건A", "kind": "totals", "source": {"category": "CCTV조사", "sheet": "summary", "table": 0}}],
}


@pytest.fixture(scope="module", params=["server", "browser"])
def api(request, tmp_path_factory):
    return Server() if request.param == "server" else Browser(tmp_path_factory.mktemp("auto"))


def test_auto_run_mark_is_kept(api, tmp_path):
    saved = api.call("POST", "/api/jobs", {"name": "조건A", "spec": CONDITION_A})
    assert saved["spec"]["auto_run"] is True
    listed = {j["name"]: j for j in api.call("GET", "/api/jobs")}
    assert listed["조건A"]["spec"]["auto_run"] is True
    off = api.call("POST", "/api/jobs", {"name": "조건B", "spec": {**CONDITION_A, "name": "조건B", "auto_run": False}})
    assert off["spec"]["auto_run"] is False
    plain = api.call("POST", "/api/jobs", {"name": "예전 작업", "spec": {k: v for k, v in CONDITION_A.items() if k != "auto_run"}})
    assert plain["spec"]["auto_run"] is False  # jobs saved before the mark existed: off

    fresh = BrowserApp(tmp_path)  # the mark survives a backup
    fresh.request("POST", "/api/backup", api.call("GET", "/api/backup"))
    assert {j["name"]: j["spec"]["auto_run"] for j in fresh.request("GET", "/api/jobs")}["조건A"] is True


@requires_muan
def test_condition_a_on_a_new_upload(api):
    batch = api.upload(muan_files())
    auto = [j["spec"] for j in api.call("GET", "/api/jobs") if j["spec"].get("auto_run")]
    assert [j["name"] for j in auto] == ["조건A"]
    result = api.call("POST", f"/api/batches/{batch['id']}/run", auto[0])
    sheet = result["sheets"][0]
    assert sheet["kind"] == "totals"
    # one 합계 row per CCTV file (사창·둔전·영해), nothing from the data rows
    assert sorted(r["district"] for r in sheet["rows"]) == ["둔전", "사창", "영해"]
    # 우선순위점수 in the source 합계 row is not the sum of its rows, and the check says so
    assert result["check_status"] == "warn"
