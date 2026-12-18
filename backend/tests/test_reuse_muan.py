"""Stage 3 acceptance: a saved job still runs on 무안 files whose columns, values and sheet names changed,
once the changes are mapped in the 별칭 사전, and the numbers match the PRD reference values."""
import json
import shutil
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.engine import Job
from app.main import app
from conftest import MUAN_DIR, muan_files, requires_muan

pytestmark = requires_muan
JOB = json.loads((Path(__file__).parent / "fixtures" / "muan_job.json").read_text(encoding="utf-8"))
PARTIAL_EXCAVATION_M = {("사창", 200): 60.4, ("사창", 250): 93.0, ("사창", 300): 48.0,
                        ("둔전", 200): 34.3, ("영해", 250): 4.5}
PARTIAL_NONDIG_SPOTS = {("사창", 200): 20, ("사창", 250): 206, ("사창", 300): 27, ("둔전", 200): 19, ("영해", 250): 0}


def make_variant(src: Path, dst: Path, rename_sheet: bool) -> None:
    """Rename two headers, swap two columns, rewrite one judgement value, optionally rename the sheet."""
    wb = openpyxl.load_workbook(src, data_only=True)  # values only: formulas would lose their cached results
    ws = wb["summary"]
    header = {str(c.value).replace("\n", ""): c.column for c in ws[3] if c.value}
    ws.cell(3, header["종합판정"]).value = "최종 판정"
    ws.cell(3, header["부분굴착(m)"]).value = "부분굴착 연장\n(m)"
    kind, dia = header["관종"], header["관경(mm)"]
    for r in range(3, ws.max_row + 1):
        a, b = ws.cell(r, kind), ws.cell(r, dia)
        a.value, b.value = b.value, a.value
    for r in range(4, ws.max_row + 1):
        cell = ws.cell(r, header["종합판정"])
        if cell.value and str(cell.value).replace("\n", "") == "부분굴착(+부분비굴착)":
            cell.value = "부분굴착+부분비굴착"
    if rename_sheet:
        ws.title = "요약표"
    wb.save(dst)


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def upload(client, files: list[tuple[Path, str]]) -> str:
    res = client.post("/api/batches", files=[("files", (p.name, p.read_bytes())) for p, _ in files],
                      data={"paths": [rel for _, rel in files]})
    assert res.status_code == 200
    return res.json()["id"]


@pytest.fixture(scope="module")
def variant_batch(client, tmp_path_factory):
    folder = tmp_path_factory.mktemp("variants") / "CCTV조사"
    folder.mkdir()
    files = []
    for f in muan_files():
        rel = str(f.relative_to(MUAN_DIR)).replace("\\", "/")
        if f.parent.name == "CCTV조사":
            target = folder / f.name.replace(".xlsx", "_변경.xlsx")
            make_variant(f, target, rename_sheet="영해" in f.name)
            files.append((target, f"CCTV조사/{target.name}"))
        else:
            copied = folder.parent / f.name
            shutil.copy(f, copied)
            files.append((copied, rel))
    return upload(client, files)


def by_kind(issues, kind):
    return {i["name"]: i for i in issues if i["kind"] == kind}


def test_variant_flow(client, variant_batch):
    # 1) the saved job no longer runs as is
    assert client.post(f"/api/batches/{variant_batch}/run", json=JOB).status_code == 422

    # 2) the pre-run check finds every changed name and offers candidates
    first = client.post(f"/api/batches/{variant_batch}/check", json=JOB).json()
    assert first["blocking"]
    sheets = by_kind(first["issues"], "missing_sheet")
    columns = by_kind(first["issues"], "missing_column")
    assert set(sheets) == {"summary"} and len(sheets["summary"]["files"]) == 1
    assert "요약표" in sheets["summary"]["options"]
    assert {"종합판정", "부분굴착(m)"} <= set(columns)
    judgement = next(c for c in columns["종합판정"]["candidates"] if "최종판정" in c)
    excavation = next(c for c in columns["부분굴착(m)"]["candidates"] if "부분굴착연장(m)" in c)
    # used by two output sheets, reported once
    assert columns["종합판정"]["used_in"] == ["CCTV_관경별공법수량: 조건", "CCTV_대상관로: 조건",
                                           "CCTV_대상관로: 보일 열"]
    assert sum(1 for i in first["issues"] if i["name"] == "종합판정") == 1

    # 3) map them in the 별칭 사전
    for body in [
        {"kind": "sheet", "category": "CCTV조사", "canonical": "summary", "alias": "요약표"},
        {"kind": "column", "category": "CCTV조사", "sheet": "summary", "canonical": "종합판정", "alias": judgement},
        {"kind": "column", "category": "CCTV조사", "sheet": "summary", "canonical": "부분굴착(m)", "alias": excavation},
    ]:
        assert client.post("/api/aliases", json=body).status_code == 200

    # 4) with the columns found, the changed filter value shows up (a warning, not a blocker)
    second = client.post(f"/api/batches/{variant_batch}/check", json=JOB).json()
    assert not second["blocking"]
    values = by_kind(second["issues"], "missing_value")
    assert set(values) == {"부분굴착(+부분비굴착)"}
    assert values["부분굴착(+부분비굴착)"]["candidates"][0] == "부분굴착+부분비굴착"
    client.post("/api/aliases", json={"kind": "value", "category": "CCTV조사", "sheet": "summary",
                                      "column": "종합판정", "canonical": "부분굴착(+부분비굴착)",
                                      "alias": "부분굴착+부분비굴착"})
    assert client.post(f"/api/batches/{variant_batch}/check", json=JOB).json()["issues"] == []

    # 5) the numbers match the reference values and the 검산 passes
    result = client.post(f"/api/batches/{variant_batch}/run", json=JOB).json()
    assert result["check_status"] == "ok"
    sheet = result["sheets"][0]
    rows = {(r["district"], r["groups"][0]): r["values"] for r in sheet["rows"]}
    measures = [m.get("column") for m in JOB["sheets"][0]["measures"]]
    exc, spots = measures.index("부분굴착(m)"), measures.index("부분비굴착(개소)")
    assert set(rows) == set(PARTIAL_EXCAVATION_M)
    for key, value in PARTIAL_EXCAVATION_M.items():
        assert rows[key][exc] == pytest.approx(value)
    for key, value in PARTIAL_NONDIG_SPOTS.items():
        assert rows[key][spots] == value


def test_original_files_still_work_with_aliases(client, variant_batch):
    original = upload(client, [(f, str(f.relative_to(MUAN_DIR)).replace("\\", "/")) for f in muan_files()])
    assert client.post(f"/api/batches/{original}/check", json=JOB).json()["issues"] == []
    assert client.post(f"/api/batches/{original}/run", json=JOB).json()["check_status"] == "ok"


def test_cross_check_flags_a_broken_total(client, tmp_path):
    """If a data row is lost, the sum no longer matches the file's own 합계 row."""
    src = next(f for f in muan_files() if "사창" in f.name and f.parent.name == "CCTV조사")
    broken = tmp_path / src.name
    wb = openpyxl.load_workbook(src, data_only=True)
    ws = wb["summary"]
    total_row = next(r for r in range(4, ws.max_row + 1) if ws.cell(r, 1).value == "합계")
    length_col = next(c.column for c in ws[3] if c.value and "관로연장" in str(c.value))
    ws.cell(total_row, length_col).value = 9999
    wb.save(broken)
    batch = upload(client, [(broken, f"CCTV조사/{broken.name}")])
    result = client.post(f"/api/batches/{batch}/run", json={"name": "x", "sheets": [JOB["sheets"][0]]}).json()
    assert result["check_status"] == "warn"
    assert any("관로연장" in c["message"] and "9999" in c["message"] for c in result["sheets"][0]["checks"])


def test_job_management(client):
    saved = client.post("/api/jobs", json={"name": "관리 테스트", "spec": JOB}).json()
    copy = client.post(f"/api/jobs/{saved['id']}/duplicate").json()
    assert copy["name"] == "관리 테스트 (복사본)" and copy["spec"]["sheets"] == saved["spec"]["sheets"]
    renamed = client.patch(f"/api/jobs/{copy['id']}", json={"name": "관리 테스트 2"}).json()
    assert renamed["name"] == "관리 테스트 2" and renamed["spec"]["name"] == "관리 테스트 2"
    assert client.patch(f"/api/jobs/{copy['id']}", json={"name": "관리 테스트"}).status_code == 409
    download = client.get(f"/api/jobs/{saved['id']}/download")
    assert json.loads(download.content)["sheets"] == Job.model_validate(JOB).model_dump()["sheets"]


def test_alias_list_and_delete(client):
    same = {"kind": "column", "category": "맨홀조사", "sheet": "결함집계(표)", "canonical": "굴착보수개소"}
    assert client.post("/api/aliases", json={**same, "alias": "굴착 보수 개소"}).status_code == 400  # spaces only
    added = client.post("/api/aliases", json={**same, "alias": "굴착보수 개소수"}).json()
    again = client.post("/api/aliases", json={**same, "alias": "굴착보수 개소수"}).json()
    assert again["id"] == added["id"]  # no duplicates
    assert any(a["id"] == added["id"] for a in client.get("/api/aliases").json())
    client.delete(f"/api/aliases/{added['id']}")
    assert all(a["id"] != added["id"] for a in client.get("/api/aliases").json())
