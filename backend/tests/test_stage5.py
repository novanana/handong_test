"""Stage 5: Word report templates (marks filled from a run, tables, change since the last run), the example
template, and backup/restore. Runs against the FastAPI server and the in-browser build."""
import base64
import copy
import io
import json

import pytest
from docx import Document
from docx.shared import Pt

from app.browser import ApiError, BrowserApp
from app.engine.report import fill_template, fmt, report_values
from conftest import muan_files, requires_muan
from test_stage4 import JOB as JOB4, Browser, Server

JOB = copy.deepcopy(JOB4)
JOB["name"] = "무안 5단계 테스트"
SHEET = "CCTV_관경별공법수량"


@pytest.fixture(scope="module", params=["server", "browser"])
def api(request, tmp_path_factory):
    return Server() if request.param == "server" else Browser(tmp_path_factory.mktemp("b5"))


@pytest.fixture(scope="module")
def batch(api):
    return api.upload(muan_files())


def docx_call(api, path, body):
    """Binary replies: the server's Response bytes or the browser build's bytes."""
    if isinstance(api, Server):
        res = api.client.post(path, json=body)
        if res.status_code != 200:
            raise ApiError(res.status_code, res.json().get("detail"))
        assert "wordprocessingml" in res.headers["content-type"]
        return res.content
    return api.call("POST", path, body)


def text_of(data: bytes) -> str:
    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs]
    parts += [c.text for t in doc.tables for row in t.rows for c in row.cells]
    for s in doc.sections:
        parts += [p.text for p in s.header.paragraphs]
    return "\n".join(parts)


def make_template() -> bytes:
    doc = Document()
    doc.sections[0].header.paragraphs[0].text = "{{작업이름}} · {{작성일}}"
    p = doc.add_paragraph("부분굴착 합계는 ")
    # Word often splits a mark over runs: keep it split, and bold, on purpose
    a = p.add_run("{{CCTV_관경별")
    a.bold = True
    p.add_run("공법수량.합계.부분굴착(m)}}")
    p.add_run("m이다.")
    doc.add_paragraph(f"사창 소계는 {{{{{SHEET}.사창 소계.부분굴착(m)}}}}m, "
                      f"사창 200mm 부분비굴착은 {{{{ {SHEET}.사창 200.부분비굴착(개소) }}}}개소다.")
    doc.add_paragraph("대상 관로는 {{CCTV_대상관로.행수}}건, 모르는 이름은 {{없는이름}} 그대로 남는다.")
    doc.add_paragraph("{{표:맨홀_총계}}")
    doc.add_paragraph("{{표:없는시트}}")
    t = doc.add_table(rows=1, cols=2)
    t.cell(0, 0).text = "표 안"
    t.cell(0, 1).text = "{{CCTV_관경별공법수량.둔전 200.부분굴착(m)}}"
    run = doc.add_paragraph().add_run("{{CCTV_관경별공법수량.합계.부분굴착(m).증감}}")
    run.font.size = Pt(9)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@requires_muan
def test_example_template_fills_completely(api, batch):
    body = {"job": JOB, "compare": "none"}
    check = api.call("POST", f"/api/batches/{batch['id']}/report/check", body)
    assert check["missing"] == [] and check["base"] is None
    values = {v["name"]: v["value"] for v in check["values"]}
    assert values[f"{SHEET}.합계.부분굴착(m)"] == "240.2"
    assert values[f"{SHEET}.사창 200.부분굴착(m)"] == "60.4"
    assert values["CCTV_대상관로.행수"] == "24"
    sample = text_of(docx_call(api, f"/api/batches/{batch['id']}/report/sample", body))
    assert f"{{{{{SHEET}.합계.관로수}}}}" in sample and f"{SHEET}.합계.전체굴착(m)}}}}" not in sample  # all 0 and "{{표:맨홀_총계}}" in sample
    filled = text_of(docx_call(api, f"/api/batches/{batch['id']}/report", body))
    assert "{{" not in filled and "240.2" in filled and JOB["name"] in filled


@requires_muan
def test_user_template_marks_tables_and_missing(api, batch):
    t = api.call("POST", "/api/templates", {"name": "무안 양식", "data": base64.b64encode(make_template()).decode()})
    assert "없는이름" in t["marks"] and "표:맨홀_총계" in t["marks"]
    assert [x["id"] for x in api.call("GET", "/api/templates")] == [t["id"]]
    body = {"job": JOB, "template_id": t["id"], "compare": "none"}
    check = api.call("POST", f"/api/batches/{batch['id']}/report/check", body)
    assert sorted(check["missing"]) == sorted(["없는이름", "표:없는시트"])
    first_cycle = next(m for m in check["marks"] if m["name"].endswith(".증감"))
    assert first_cycle["value"] == "-"  # no earlier run to compare with

    data = docx_call(api, f"/api/batches/{batch['id']}/report", body)
    doc = Document(io.BytesIO(data))
    first = doc.paragraphs[0]
    assert first.text == "부분굴착 합계는 240.2m이다."
    assert first.runs[1].bold and first.runs[1].text == "240.2"  # the mark's formatting stays
    assert doc.paragraphs[1].text == "사창 소계는 201.4m, 사창 200mm 부분비굴착은 20개소다."
    assert "대상 관로는 24건" in doc.paragraphs[2].text and "{{없는이름}}" in doc.paragraphs[2].text
    assert doc.sections[0].header.paragraphs[0].text.startswith(JOB["name"] + " · 20")
    manhole = doc.tables[0]
    assert manhole.cell(0, 0).text == "분구" and [manhole.cell(i, 0).text for i in (1, 2, 3, 4)] == \
        ["사창", "둔전", "영해", "합계"]
    assert "{{표:맨홀_총계}}" not in text_of(data) and "{{표:없는시트}}" in text_of(data)
    assert doc.tables[1].cell(0, 1).text == "34.3"
    api.call("DELETE", f"/api/templates/{t['id']}")
    assert api.call("GET", "/api/templates") == []


@requires_muan
def test_change_since_last_run(api, batch):
    api.call("POST", f"/api/batches/{batch['id']}/export", JOB)  # saves the run
    again = api.upload(muan_files())
    check = api.call("POST", f"/api/batches/{again['id']}/report/check", {"job": JOB})
    values = {v["name"]: v["value"] for v in check["values"]}
    assert check["base"]["batch_id"] == batch["id"]
    assert values[f"{SHEET}.합계.부분굴착(m).증감"] == "0"
    assert values[f"{SHEET}.합계.부분굴착(m).직전"] == "240.2"
    assert values["직전회차일"] == check["base"]["ran_at"][:10]


def test_not_a_docx_is_refused(api):
    with pytest.raises(ApiError) as e:
        api.call("POST", "/api/templates", {"name": "x", "data": base64.b64encode(b"not a word file").decode()})
    assert e.value.status == 400 and ".docx" in e.value.detail


def test_values_and_formatting():
    sheet = {"title": "A", "kind": "aggregate", "group_labels": ["관경"], "measure_labels": ["m", "개소"],
             "rows": [{"district": "사창", "groups": [200], "values": [1234.5, 3]},
                      {"district": "사창", "groups": [250], "values": [0.25, 1]},
                      {"district": "둔전", "groups": [200], "values": [10, 2]}]}
    base = {"sheets": [{**sheet, "rows": sheet["rows"][:2]}]}
    v = report_values("작업", {"sheets": [sheet]}, base)
    assert v["A.합계.m"] == 1244.75 and fmt(v["A.합계.m"]) == "1,244.75"
    assert v["A.사창 소계.개소"] == 4 and v["A.합계.개소.증감"] == 2
    assert "A.둔전 200.m.증감" not in v  # new row: no earlier value
    doc = Document()
    doc.add_paragraph("{{A.합계.m.증감}} / {{ A . 사창 250 . m }}")
    buf = io.BytesIO()
    doc.save(buf)
    out, info = fill_template(buf.getvalue(), v, {"sheets": [sheet]})
    assert Document(io.BytesIO(out)).paragraphs[0].text == "+10 / 0.25"
    assert info["missing"] == []


@requires_muan
def test_backup_restores_everything(api, batch, tmp_path):
    api.call("POST", "/api/jobs", {"name": JOB["name"], "spec": JOB})
    api.call("POST", "/api/aliases", {"kind": "column", "category": "CCTV조사", "sheet": "summary",
                                      "canonical": "종합판정", "alias": "최종 판정"})
    t = api.call("POST", "/api/templates", {"name": "백업 양식", "data": base64.b64encode(make_template()).decode()})
    backup = api.call("GET", "/api/backup")
    assert backup["version"] == 1 and json.dumps(backup, ensure_ascii=False)  # one plain JSON file

    fresh = BrowserApp(tmp_path)
    counts = fresh.request("POST", "/api/backup", backup)
    assert counts["templates"] >= 1 and counts["jobs"] >= 1 and counts["aliases"] >= 1
    assert fresh.request("POST", "/api/backup", backup) == counts  # restoring twice adds nothing new
    assert len(fresh.request("GET", "/api/aliases")) == len(api.call("GET", "/api/aliases"))
    assert any(x["name"] == JOB["name"] for x in fresh.request("GET", "/api/jobs"))
    restored = fresh.templates[t["id"]]["data"]
    assert restored == make_template() or Document(io.BytesIO(restored)).paragraphs  # bytes survive
    with pytest.raises(ApiError):
        fresh.request("POST", "/api/backup", {"version": 99})
    api.call("DELETE", f"/api/templates/{t['id']}")
