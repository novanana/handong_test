import pytest
from fastapi.testclient import TestClient

from app.main import app
from conftest import MUAN_DIR, muan_files, requires_muan


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def muan_batch(client):
    files = muan_files(include_lock_files=True)
    payload = [("files", (f.name, f.read_bytes())) for f in files]
    paths = [("paths", str(f.relative_to(MUAN_DIR)).replace("\\", "/")) for f in files]
    res = client.post("/api/batches", files=payload, data=dict(paths=[p for _, p in paths]))
    assert res.status_code == 200, res.text
    return res.json()


@requires_muan
def test_upload_skips_lock_file_and_parses_nine(muan_batch):
    statuses = [f["status"] for f in muan_batch["files"]]
    assert statuses.count("parsed") == 9
    skipped = [f for f in muan_batch["files"] if f["status"] == "skipped"]
    assert all(f["name"].startswith("~$") for f in skipped)


@requires_muan
def test_upload_classifies_district_and_category(muan_batch):
    parsed = [f for f in muan_batch["files"] if f["status"] == "parsed"]
    pairs = sorted((f["category"], f["district"]) for f in parsed)
    assert pairs == sorted((c, d) for c in ["CCTV조사", "맨홀조사", "연막조사"] for d in ["사창", "둔전", "영해"])


@requires_muan
def test_sheet_preview(client, muan_batch):
    f = next(f for f in muan_batch["files"] if f["category"] == "연막조사" and f["district"] == "사창")
    idx = next(s["index"] for s in f["sheets"] if s["name"] == "조사결과표")
    res = client.get(f"/api/files/{f['id']}/sheets/{idx}")
    assert res.status_code == 200
    body = res.json()
    assert body["row_kinds"]["25"]["kind"] == "total"
    assert body["row_kinds"]["26"]["kind"] == "excluded"
    assert body["grid"][24][0] == "계"
    assert body["tables"][0]["meta"] == {"처리구역": "몽탄_사창마을"}


@requires_muan
def test_patch_district(client, muan_batch):
    f = next(f for f in muan_batch["files"] if f["status"] == "parsed")
    res = client.patch(f"/api/files/{f['id']}", json={"district": "테스트분구"})
    assert res.json()["district"] == "테스트분구"
    assert res.json()["district_source"] == "사용자 지정"


def test_cp949_file_name_is_repaired(client):
    garbled = "맨홀 조사 보고서) 몽탄_사창.csv".encode("cp949").decode("latin-1")
    res = client.post("/api/batches", files=[("files", (garbled, "구분,값\n가,1\n".encode("cp949")))],
                      data={"paths": [garbled]})
    f = res.json()["files"][0]
    assert f["name"] == "맨홀 조사 보고서) 몽탄_사창.csv"
    assert (f["category"], f["district"]) == ("맨홀조사", "사창")


def test_batch_list(client):
    assert client.get("/api/batches").status_code == 200
