"""Stage 3 acceptance: 20 chat instructions against the 무안 files, graded automatically.

Calls the real Claude API (costs money). Needs ANTHROPIC_API_KEY and the 무안 survey folders.
    cd backend
    .venv/Scripts/python evals/chat_scenarios.py            # all scenarios
    .venv/Scripts/python evals/chat_scenarios.py 1 5 14     # some of them
Pass mark: 18 of 20.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

os.environ.setdefault("REPORT_DATA_DIR", tempfile.mkdtemp(prefix="report-eval-"))
os.environ["REPORT_ENABLE_CHAT"] = "1"  # the chat is off by default; this script exists to test it
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

MUAN = ROOT.parent
MUAN_JOB = json.loads((ROOT / "tests" / "fixtures" / "muan_job.json").read_text(encoding="utf-8"))
EMPTY = {"name": "집계", "sheets": []}


def norm(v: Any) -> str:
    return "".join(str(v).split())


def sheet(job: dict, title_part: str) -> dict | None:
    return next((s for s in job["sheets"] if title_part in s["title"]), None)


def cctv_aggregate(job: dict) -> dict | None:
    return next((s for s in job["sheets"] if s["kind"] == "aggregate" and s["source"]["category"] == "CCTV조사"), None)


def filter_values(s: dict, column_part: str) -> set[str]:
    return {norm(v) for f in s.get("filters", []) if column_part in f["column"] for v in f["values"]}


def measure_columns(s: dict) -> list[str]:
    return [norm(m.get("column") or "") for m in s.get("measures", [])]


Check = Callable[[dict | None, str], bool]
SCENARIOS: list[tuple[str, dict, Check]] = [
    ("CCTV는 summary 시트에서 종합판정이 부분굴착, 부분굴착(+부분비굴착)인 것만 관경별로 정비공법 수량을 합쳐줘", EMPTY,
     lambda j, t: bool(j) and (s := cctv_aggregate(j)) is not None
     and filter_values(s, "종합판정") == {"부분굴착", "부분굴착(+부분비굴착)"}
     and any("관경" in g for g in s["group_by"]) and any("부분굴착(m)" in c for c in measure_columns(s))),
    ("CCTV 집계에 모니터링 관로도 포함해줘", MUAN_JOB,
     lambda j, t: bool(j) and "모니터링" in filter_values(cctv_aggregate(j), "종합판정")),
    ("맨홀 총계는 굴착보수개소, 부분보수개소 열만 남겨줘", MUAN_JOB,
     lambda j, t: bool(j) and {norm(c) for c in sheet(j, "맨홀")["columns"]} == {"굴착보수개소", "부분보수개소"}),
    ("연막 총계에서 배수설비 불량률 열은 빼줘", MUAN_JOB,
     lambda j, t: bool(j) and bool(sheet(j, "연막")["columns"])
     and not any("불량률" in c for c in sheet(j, "연막")["columns"])),
    ("CCTV 관경별 집계를 관종별로도 나눠줘", MUAN_JOB,
     lambda j, t: bool(j) and any("관종" in g for g in cctv_aggregate(j)["group_by"])),
    ("관로수 열 이름을 '대상 관로 수'로 바꿔줘", MUAN_JOB,
     lambda j, t: bool(j) and any(m["agg"] == "count" and m.get("label") == "대상 관로 수"
                                  for m in cctv_aggregate(j)["measures"])),
    ("CCTV 집계에서 준설 관련 열은 빼줘", MUAN_JOB,
     lambda j, t: bool(j) and not any("준설" in c for c in measure_columns(cctv_aggregate(j)))
     and any("부분굴착(m)" in c for c in measure_columns(cctv_aggregate(j)))),
    ("CCTV_대상관로 시트는 필요 없어. 지워줘", MUAN_JOB,
     lambda j, t: bool(j) and len(j["sheets"]) == 3 and sheet(j, "대상관로") is None),
    ("CCTV 집계는 관경 300mm 이상만 해줘", MUAN_JOB,
     lambda j, t: bool(j) and any("관경" in f["column"] and (
         (f["op"] in ("gte",) and float(f["values"][0]) == 300) or (f["op"] == "gt" and float(f["values"][0]) < 300)
         or (f["op"] == "in" and {norm(v) for v in f["values"]} == {"300"}))
         for f in cctv_aggregate(j)["filters"])),
    ("결과 파일 이름을 '무안 정비수량 2026'으로 해줘", MUAN_JOB,
     lambda j, t: bool(j) and j["name"] == "무안 정비수량 2026" and len(j["sheets"]) == 4),
    ("맨홀 결함집계(표) 시트의 합계 행을 분구별로 모아줘", EMPTY,
     lambda j, t: bool(j) and any(s["kind"] == "totals" and s["source"]["category"] == "맨홀조사"
                                  and norm(s["source"]["sheet"]) == "결함집계(표)" for s in j["sheets"])),
    ("연막 조사결과표의 계 행을 분구별로 모아줘", EMPTY,
     lambda j, t: bool(j) and any(s["kind"] == "totals" and s["source"]["category"] == "연막조사"
                                  and s["source"]["sheet"] == "조사결과표" for s in j["sheets"])),
    ("CCTV 집계에 부분굴착 연장의 평균도 추가해줘", MUAN_JOB,
     lambda j, t: bool(j) and any(m["agg"] == "avg" and "부분굴착(m)" in norm(m.get("column") or "")
                                  for m in cctv_aggregate(j)["measures"])),
    ("사창 250mm 부분굴착은 몇 m야?", MUAN_JOB, lambda j, t: j is None and "93" in t),
    ("둔전에서 집계에 빠진 관로는 몇 개고 왜 빠졌어?", MUAN_JOB,
     lambda j, t: j is None and "5" in t and "모니터링" in t and "부분비굴착" in t),
    ("부분비굴착 판정을 받은 관로도 포함해서 다시 집계해줘", MUAN_JOB,
     lambda j, t: bool(j) and "부분비굴착" in filter_values(cctv_aggregate(j), "종합판정")),
    ("CCTV 집계는 PVC 관만 해줘", MUAN_JOB,
     lambda j, t: bool(j) and "PVC" in filter_values(cctv_aggregate(j), "관종")),
    ("모든 결과 시트 이름 앞에 '무안_'을 붙여줘", MUAN_JOB,
     lambda j, t: bool(j) and len(j["sheets"]) == 4 and all(s["title"].startswith("무안_") for s in j["sheets"])),
    ("이상한 값 빼줘", MUAN_JOB, lambda j, t: j is None and ("?" in t or "까요" in t or "할까" in t)),
    ("CCTV summary 관로를 종합판정별로 몇 개인지 세줘", EMPTY,
     lambda j, t: bool(j) and (s := cctv_aggregate(j)) is not None and any("종합판정" in g for g in s["group_by"])
     and any(m["agg"] == "count" for m in s["measures"]) and not s.get("filters")),
]


def main(selected: list[int]) -> None:
    files = [f for folder in ("CCTV조사", "맨홀조사", "연막조사") for f in sorted((MUAN / folder).glob("*.xls*"))
             if not f.name.startswith("~$")]
    if len(files) != 9:
        sys.exit("무안 조사자료 9개 파일이 필요해요")
    with TestClient(app) as client:
        status = client.get("/api/assistant/status").json()
        if not status["available"]:
            sys.exit(status["message"])
        batch = client.post("/api/batches", files=[("files", (f.name, f.read_bytes())) for f in files],
                            data={"paths": [f"{f.parent.name}/{f.name}" for f in files]}).json()["id"]
        passed, report = 0, []
        for n in selected:
            text, job, check = SCENARIOS[n - 1]
            chat = client.post(f"/api/batches/{batch}/chats").json()["id"]
            started = time.time()
            res = client.post(f"/api/chats/{chat}/messages", json={"text": text, "job": job})
            events = [json.loads(c[6:]) for c in res.text.split("\n\n") if c.startswith("data: ")]
            reply = "".join(e["text"] for e in events if e["type"] == "text")
            proposal = next((e["job"] for e in reversed(events) if e["type"] == "proposal"), None)
            errors = [e["message"] for e in events if e["type"] == "error"]
            try:
                ok = not errors and check(proposal, reply)
            except (KeyError, TypeError, ValueError, IndexError):
                ok = False
            passed += ok
            tools = [e["label"] for e in events if e["type"] == "tool"]
            report.append({"n": n, "ok": ok, "seconds": round(time.time() - started, 1), "text": text,
                           "tools": tools, "reply": reply, "errors": errors, "proposal": proposal})
            print(f"{'PASS' if ok else 'FAIL'} {n:2d} ({report[-1]['seconds']}s, 도구 {len(tools)}회) {text}")
            if not ok:
                print(f"      답: {reply[:300]}")
                if errors:
                    print(f"      오류: {errors}")
        out = ROOT / "evals" / f"result-{time.strftime('%Y%m%d-%H%M%S')}.json"
        out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n{passed}/{len(selected)} 통과 (기준 18/20) · 자세한 결과: {out}")


if __name__ == "__main__":
    main([int(a) for a in sys.argv[1:]] or list(range(1, len(SCENARIOS) + 1)))
