"""Tools the chat assistant can call. All of them read; propose_job only hands a spec to the screen."""
from __future__ import annotations

import json
from typing import Any, Callable

from pydantic import ValidationError

from ..engine import Job, SourceFile, SpecError, run_job
from ..engine.run import norm

SOURCE_PROPS = {
    "category": {"type": "string", "description": "조사 종류 (자료 목록의 이름 그대로)"},
    "sheet": {"type": "string", "description": "시트 이름"},
    "table": {"type": "integer", "description": "시트 안 표 번호, 0부터"},
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_columns",
        "description": "한 표의 열 목록을 돌려줍니다. 열마다 label(전체 이름), name(짧은 이름), 종류(number/text/"
                       "mixed/empty)와 실제 값 종류(최대 60개)가 있습니다. 필터나 묶음에 쓸 열과 값을 정하기 전에 부르세요.",
        "input_schema": {"type": "object", "properties": SOURCE_PROPS, "required": ["category", "sheet"]},
    },
    {
        "name": "preview",
        "description": "조회 명세를 서버에서 실행해 결과 요약을 돌려줍니다: 시트별 행 수, 앞쪽 결과 행, 파일별 포함·제외 "
                       "행 수와 제외 사유, 경고. 명세가 틀리면 무엇이 틀렸는지 알려줍니다. 숫자는 여기서 나온 것만 쓰세요.",
        "eager_input_streaming": True,
        "input_schema": {
            "type": "object",
            "properties": {"job": {"type": "object", "description": "조회 명세 전체"}},
            "required": ["job"],
        },
    },
    {
        "name": "propose_job",
        "description": "확인을 마친 조회 명세 전체를 사용자 화면에 제안합니다. 사용자가 [적용]을 눌러야 반영됩니다. "
                       "명세를 바꿀 때만 부르세요.",
        "eager_input_streaming": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "job": {"type": "object", "description": "조회 명세 전체 (바꾸지 않은 시트도 포함)"},
                "summary": {"type": "string", "description": "무엇을 바꿨는지 한두 문장"},
            },
            "required": ["job", "summary"],
        },
    },
]


class ToolError(Exception):
    """Returned to the model as an is_error tool result."""


def _job_from(args: dict[str, Any]) -> Job:
    raw = args.get("job")
    if not isinstance(raw, dict):
        raise ToolError("job은 조회 명세 객체여야 해요")
    try:
        return Job.model_validate(raw)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:8])
        raise ToolError(f"명세 형식이 맞지 않아요: {problems}") from exc


def get_columns(schema: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    cat = schema["categories"].get(args.get("category", ""))
    if cat is None:
        raise ToolError(f"조사 종류 '{args.get('category')}'가 없어요. 있는 것: {', '.join(schema['categories'])}")
    sheet = next((s for s in cat["sheets"] if norm(s["name"]) == norm(args.get("sheet"))), None)
    if sheet is None:
        raise ToolError(f"시트 '{args.get('sheet')}'가 없어요. 있는 것: {', '.join(s['name'] for s in cat['sheets'])}")
    table = next((t for t in sheet["tables"] if t["index"] == int(args.get("table") or 0)), None)
    if table is None:
        raise ToolError(f"표 {args.get('table')}가 없어요. 이 시트의 표: {[t['index'] for t in sheet['tables']]}")
    return {
        "sheet": sheet["name"], "table": table["index"], "title": table["title"],
        "data_rows": table["data_rows"], "total_rows": table["total_rows"],
        "columns": [{"label": c["label"], "name": c["name"], "kind": c["kind"], "values": c["values"][:60],
                     "distinct_count": c["distinct_count"]} for c in table["columns"]],
    }


def summarize_result(result: dict[str, Any], max_rows: int = 15) -> dict[str, Any]:
    sheets = []
    for s in result["sheets"]:
        if s["kind"] == "aggregate":
            header = ["분구", *s["group_labels"], *s["measure_labels"]]
            rows = [[r["district"], *r["groups"], *r["values"]] for r in s["rows"]]
        else:
            header = ["분구", *s["labels"]]
            rows = [[r["district"], *r["values"]] for r in s["rows"]]
        sheets.append({
            "title": s["title"], "kind": s["kind"], "row_count": len(rows), "header": header,
            "rows": rows[:max_rows], "rows_truncated": len(rows) > max_rows,
            "files": [{"file": f["file"], "district": f["district"], "rows": f["rows"], "included": f["included"],
                       "excluded": f["excluded"], "warning": f["warning"]} for f in s["files"]],
            "warnings": s["warnings"][:10],
        })
    return {"sheets": sheets}


def preview(files: list[SourceFile], districts: list[str], args: dict[str, Any]) -> dict[str, Any]:
    job = _job_from(args)
    try:
        return summarize_result(run_job(job, files, districts))
    except SpecError as exc:
        raise ToolError(str(exc)) from exc


def propose_job(files: list[SourceFile], districts: list[str], args: dict[str, Any]) -> tuple[dict[str, Any], Job]:
    job = _job_from(args)
    try:
        run_job(job, files, districts)  # a proposal must at least run
    except SpecError as exc:
        raise ToolError(f"이 명세는 실행되지 않아요: {exc}") from exc
    return {"status": "화면에 제안했어요. 사용자가 적용 여부를 정합니다."}, job


def run_tool(name: str, args: Any, schema: dict[str, Any], files: list[SourceFile], districts: list[str],
             on_proposal: Callable[[Job, str], None]) -> tuple[str, bool]:
    """Execute one tool call; returns (content for the tool_result, is_error)."""
    if not isinstance(args, dict):
        return json.dumps({"INVALID_JSON": str(args)}, ensure_ascii=False), True
    try:
        if name == "get_columns":
            out = get_columns(schema, args)
        elif name == "preview":
            out = preview(files, districts, args)
        elif name == "propose_job":
            out, job = propose_job(files, districts, args)
            on_proposal(job, str(args.get("summary") or ""))
        else:
            raise ToolError(f"모르는 도구예요: {name}")
        return json.dumps(out, ensure_ascii=False, default=str), False
    except ToolError as exc:
        return str(exc), True
