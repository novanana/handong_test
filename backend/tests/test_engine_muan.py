"""Stage 2 acceptance: the 무안 job reproduces the verified numbers, through the API and in the exported file."""
import io
import json
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.main import app
from conftest import MUAN_DIR, muan_files, requires_muan

pytestmark = requires_muan
JOB = json.loads((Path(__file__).parent / "fixtures" / "muan_job.json").read_text(encoding="utf-8"))

# PRD "검증 기준값 (회귀 테스트용)"
PARTIAL_EXCAVATION_M = {("사창", 200): 60.4, ("사창", 250): 93.0, ("사창", 300): 48.0,
                        ("둔전", 200): 34.3, ("영해", 250): 4.5}
PARTIAL_NONDIG_SPOTS = {("사창", 200): 20, ("사창", 250): 206, ("사창", 300): 27, ("둔전", 200): 19, ("영해", 250): 0}
MANHOLE_DIG_PART = {"사창": (4, 24), "둔전": (5, 4), "영해": (0, 2)}
EXCLUDED = {"사창": {"종합판정 = 모니터링": 2, "종합판정 = 전체비굴착": 1},
            "둔전": {"종합판정 = 모니터링": 2, "종합판정 = 부분비굴착": 3},
            "영해": {"종합판정 = 모니터링": 1, "종합판정 = 부분비굴착": 1}}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def batch_id(client):
    files = muan_files()
    res = client.post("/api/batches", files=[("files", (f.name, f.read_bytes())) for f in files],
                      data={"paths": [str(f.relative_to(MUAN_DIR)).replace("\\", "/") for f in files]})
    return res.json()["id"]


@pytest.fixture(scope="module")
def result(client, batch_id):
    res = client.post(f"/api/batches/{batch_id}/run", json=JOB)
    assert res.status_code == 200, res.text
    return {s["title"]: s for s in res.json()["sheets"]}


def test_cctv_aggregate_matches_reference(result):
    sheet = result["CCTV_관경별공법수량"]
    labels = sheet["measure_labels"]
    by_key = {(r["district"], r["groups"][0]): dict(zip(labels, r["values"])) for r in sheet["rows"]}
    assert set(by_key) == set(PARTIAL_EXCAVATION_M)
    for key, value in PARTIAL_EXCAVATION_M.items():
        assert by_key[key]["부분굴착(m)"] == pytest.approx(value)
    for key, value in PARTIAL_NONDIG_SPOTS.items():
        assert by_key[key]["부분비굴착(개소)"] == value
    assert sum(v["관로수"] for v in by_key.values()) == 24


def test_cctv_excluded_reasons(result):
    files = {f["district"]: f for f in result["CCTV_관경별공법수량"]["files"]}
    for district, reasons in EXCLUDED.items():
        assert {e["reason"]: e["count"] for e in files[district]["excluded"]} == reasons


def test_list_has_24_pipes(result):
    rows = result["CCTV_대상관로"]["rows"]
    assert len(rows) == 24
    assert result["CCTV_대상관로"]["labels"][0] == "관로번호"


def test_manhole_totals(result):
    sheet = result["맨홀_총계"]
    for row in sheet["rows"]:
        values = dict(zip(sheet["labels"], row["values"]))
        assert (values["굴착보수개소"], values["부분보수개소"]) == MANHOLE_DIG_PART[row["district"]]
    assert "맨홀총계" not in sheet["labels"]  # the column holding the word "합계" is dropped


def test_smoke_totals(result):
    sheet = result["연막_총계"]
    values = {r["district"]: dict(zip(sheet["labels"], r["values"])) for r in sheet["rows"]}
    assert values["사창"]["조사연장(m)"] == pytest.approx(1890.9)
    assert values["영해"]["누연이상항목 배수설비계 오수배기관"] == 2  # totals keep the full header label


def test_export_workbook(client, batch_id):
    res = client.post(f"/api/batches/{batch_id}/export", json=JOB)
    assert res.status_code == 200
    assert "filename*=UTF-8''" in res.headers["content-disposition"]
    wb = openpyxl.load_workbook(io.BytesIO(res.content))
    assert wb.sheetnames == ["CCTV_관경별공법수량", "CCTV_대상관로", "맨홀_총계", "연막_총계"]
    ws = wb["CCTV_관경별공법수량"]
    header = [c.value for c in ws[4]]
    assert header[:4] == ["분구", "관경(mm)", "관로수", "연장(m)"]
    rows = {(r[0], r[1]): r for r in ws.iter_rows(min_row=5, values_only=True) if isinstance(r[1], int)}
    assert rows[("사창", 250)][header.index("부분굴착(m)")] == 93
    subtotal = next(r for r in ws.iter_rows(min_row=5) if r[0].value == "사창 소계")
    assert subtotal[header.index("부분굴착(m)")].value.startswith("=SUM(")
    total = next(r for r in ws.iter_rows(min_row=5) if r[0].value == "합계")
    assert total[2].value.startswith("=")
    smoke = wb["연막_총계"]
    smoke_header = [c.value for c in smoke[4]]
    smoke_total = [c.value for c in next(r for r in smoke.iter_rows(min_row=5) if r[0].value == "합계")]
    assert smoke_total[smoke_header.index("배수설비불량률(%)")] is None  # ratios are not summed


def test_schema_offers_judgement_values(client, batch_id):
    schema = client.get(f"/api/batches/{batch_id}/schema").json()["categories"]
    summary = next(s for s in schema["CCTV조사"]["sheets"] if s["name"] == "summary")
    col = next(c for c in summary["tables"][0]["columns"] if c["name"] == "종합판정")
    assert col["kind"] == "text"
    assert {"부분굴착", "부분굴착(+부분비굴착)", "모니터링"} <= set(col["values"])
    diameter = next(c for c in summary["tables"][0]["columns"] if c["name"] == "관경(mm)")
    assert diameter["kind"] == "number"


def test_bad_column_is_explained(client, batch_id):
    bad = {"name": "x", "sheets": [{**JOB["sheets"][0], "group_by": ["관경"]}]}
    res = client.post(f"/api/batches/{batch_id}/run", json=bad)
    assert res.status_code == 422
    assert "관경(mm)" in res.json()["detail"]


def test_save_and_list_job(client):
    res = client.post("/api/jobs", json={"name": "무안 테스트", "spec": JOB})
    assert res.status_code == 200
    again = client.post("/api/jobs", json={"name": "무안 테스트", "spec": JOB})
    assert again.json()["id"] == res.json()["id"]  # same name replaces
    names = [j["name"] for j in client.get("/api/jobs").json()]
    assert names.count("무안 테스트") == 1
