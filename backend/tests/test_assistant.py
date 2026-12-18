"""Stage 3: the chat loop, with a scripted stand-in for the Claude client (no network, no cost)."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.main import app
from conftest import MUAN_DIR, muan_files, requires_muan

pytestmark = requires_muan
JOB = json.loads((Path(__file__).parent / "fixtures" / "muan_job.json").read_text(encoding="utf-8"))
CCTV_ONLY = {"name": "CCTV", "sheets": [JOB["sheets"][0]]}


class Block:
    def __init__(self, type, **fields):
        self.type = type
        self.__dict__.update(fields)
        self._fields = {"type": type, **fields}

    def to_dict(self):
        return dict(self._fields)


class Event:
    def __init__(self, text):
        self.type, self.text = "text", text


class Message:
    def __init__(self, content, stop_reason):
        self.content, self.stop_reason = content, stop_reason


class Stream:
    def __init__(self, message):
        self.message = message

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        return iter([Event(b.text) for b in self.message.content if b.type == "text"])

    def get_final_message(self):
        return self.message


class FakeClient:
    """Replays scripted assistant turns and records every request."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.beta = self
        self.messages = self

    def stream(self, **kwargs):
        self.calls.append(json.loads(json.dumps(kwargs, default=str)))
        return Stream(self.script.pop(0))


def tool(id_, name, input_):
    return Block("tool_use", id=id_, name=name, input=input_)


def sse(res):
    return [json.loads(chunk[len("data: "):]) for chunk in res.text.split("\n\n") if chunk.startswith("data: ")]


@pytest.fixture(autouse=True)
def chat_on(monkeypatch):
    """The chat is off by default; these tests exercise it switched on."""
    from app import config

    monkeypatch.setattr(config, "CHAT_ENABLED", True)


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


def use_fake(monkeypatch, script):
    fake = FakeClient(script)
    monkeypatch.setattr(main, "get_client", lambda: fake)
    return fake


def test_tool_loop_proposes_a_job(client, batch_id, monkeypatch):
    fake = use_fake(monkeypatch, [
        Message([Block("text", text="열을 확인할게요."), tool("t1", "get_columns", {"category": "CCTV조사", "sheet": "summary"})], "tool_use"),
        Message([tool("t2", "preview", {"job": CCTV_ONLY})], "tool_use"),
        Message([tool("t3", "propose_job", {"job": CCTV_ONLY, "summary": "부분굴착 관로만 관경별로 합산"})], "tool_use"),
        Message([Block("text", text="제안했어요.")], "end_turn"),
    ])
    chat = client.post(f"/api/batches/{batch_id}/chats").json()
    res = client.post(f"/api/chats/{chat['id']}/messages",
                      json={"text": "부분굴착 관로만 관경별로 합쳐줘", "job": {"name": "집계", "sheets": []}})
    events = sse(res)
    kinds = [e["type"] for e in events]
    assert kinds.count("tool") == 3 and kinds[-1] == "done"
    assert all(e["ok"] for e in events if e["type"] == "tool_done")
    proposal = next(e for e in events if e["type"] == "proposal")
    assert proposal["job"]["sheets"][0]["title"] == "CCTV_관경별공법수량"
    assert "".join(e["text"] for e in events if e["type"] == "text") == "열을 확인할게요.제안했어요."

    first = fake.calls[0]
    assert first["model"] == "claude-opus-5-5"
    assert first["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in first["betas"]
    assert first["output_config"] == {"effort": "medium"}
    assert "업로드된 자료 목록" in first["messages"][0]["content"][0]["text"]  # catalog on the first turn

    columns_result = fake.calls[1]["messages"][-1]["content"][0]
    assert columns_result["tool_use_id"] == "t1" and not columns_result["is_error"]
    judgement = next(c for c in json.loads(columns_result["content"])["columns"] if c["name"] == "종합판정")
    assert "부분굴착(+부분비굴착)" in judgement["values"]
    preview = json.loads(fake.calls[2]["messages"][-1]["content"][0]["content"])
    assert preview["sheets"][0]["row_count"] == 5  # numbers come from the engine

    saved = client.get(f"/api/chats/{chat['id']}").json()["transcript"]
    assert saved[0] == {"role": "user", "text": "부분굴착 관로만 관경별로 합쳐줘"}
    assert saved[1]["proposal"]["summary"] == "부분굴착 관로만 관경별로 합산"
    assert [t["label"] for t in saved[1]["tools"]] == ["열 확인: CCTV조사 · summary", "미리보기 실행", "명세 제안"]


def test_invalid_proposal_is_returned_as_tool_error(client, batch_id, monkeypatch):
    bad = {"name": "x", "sheets": [{**CCTV_ONLY["sheets"][0], "group_by": ["관경"]}]}
    fake = use_fake(monkeypatch, [
        Message([tool("t1", "propose_job", {"job": bad, "summary": "?"})], "tool_use"),
        Message([Block("text", text="열 이름을 고쳐야 해요.")], "end_turn"),
    ])
    chat = client.post(f"/api/batches/{batch_id}/chats").json()
    events = sse(client.post(f"/api/chats/{chat['id']}/messages", json={"text": "관경별로"}))
    assert not any(e["type"] == "proposal" for e in events)
    result = fake.calls[1]["messages"][-1]["content"][0]
    assert result["is_error"] and "관경(mm)" in result["content"]


def test_history_is_append_only_across_turns(client, batch_id, monkeypatch):
    fake = use_fake(monkeypatch, [
        Message([Block("thinking", thinking="", signature="sig-1"), Block("text", text="첫 답")], "end_turn"),
        Message([Block("text", text="두 번째 답")], "end_turn"),
    ])
    chat = client.post(f"/api/batches/{batch_id}/chats").json()
    client.post(f"/api/chats/{chat['id']}/messages", json={"text": "첫 질문"})
    client.post(f"/api/chats/{chat['id']}/messages", json={"text": "두 번째 질문"})
    second = fake.calls[1]["messages"]
    assert second[0] == fake.calls[0]["messages"][0]  # earlier turns are resent unchanged
    assert second[1]["content"][0] == {"type": "thinking", "thinking": "", "signature": "sig-1"}
    assert "업로드된 자료 목록" not in json.dumps(second[2], ensure_ascii=False)  # catalog only once


def test_chat_is_off_unless_enabled(client, batch_id, monkeypatch):
    from app import config

    monkeypatch.setattr(config, "CHAT_ENABLED", False)
    status = client.get("/api/assistant/status").json()
    assert status["enabled"] is False and status["available"] is False
    assert client.post(f"/api/batches/{batch_id}/chats").status_code == 403
    assert client.post("/api/chats/anything/messages", json={"text": "x"}).status_code == 403


def test_missing_credentials_are_reported(client, monkeypatch):
    from app.assistant import chat as chat_module

    class NoAuth:
        api_key = auth_token = None
        _token_cache = None

    monkeypatch.setattr(chat_module, "_build_client", lambda: NoAuth())
    monkeypatch.setattr(main, "get_client", chat_module.get_client)
    status = client.get("/api/assistant/status").json()
    assert status["available"] is False and "ANTHROPIC_API_KEY" in status["message"]


def test_api_errors_reach_the_screen(client, batch_id, monkeypatch):
    import anthropic
    import httpx2

    class Failing:
        beta = messages = None

        def stream(self, **_):
            request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
            raise anthropic.RateLimitError("rate", response=httpx2.Response(429, request=request), body=None)

    failing = Failing()
    failing.beta = failing.messages = failing
    monkeypatch.setattr(main, "get_client", lambda: failing)
    chat = client.post(f"/api/batches/{batch_id}/chats").json()
    events = sse(client.post(f"/api/chats/{chat['id']}/messages", json={"text": "합쳐줘"}))
    assert events[-1]["type"] == "error" and "요청이 너무 많아요" in events[-1]["message"]
