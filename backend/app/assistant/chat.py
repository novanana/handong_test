"""One chat turn: send the instruction to Claude, run the tools it asks for, stream events to the screen.

The API conversation is stored append-only (every assistant turn exactly as returned, thinking blocks
included), because current models reject a history whose earlier turns were edited.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from typing import Any, Iterator

import anthropic

from ..engine import Job, SourceFile
from .prompts import SYSTEM_PROMPT, user_turn
from .tools import TOOLS, run_tool

MODEL = os.environ.get("REPORT_CHAT_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("REPORT_CHAT_EFFORT", "medium")
MAX_STEPS = 12  # model calls per user message
MAX_JSON_RETRIES = 2


class AssistantUnavailable(RuntimeError):
    pass


NO_CREDENTIALS = "Claude API 키가 설정되지 않았어요. 백엔드를 실행하기 전에 ANTHROPIC_API_KEY 환경변수를 설정해 주세요."


@lru_cache(maxsize=1)
def _build_client() -> anthropic.Anthropic:
    return anthropic.Anthropic()


def get_client() -> anthropic.Anthropic:
    """Credentials come from the environment (ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN or an `ant auth login` profile).

    The SDK only checks them when a request is sent, so look for any configured source up front
    (whether one is set, never its value) to tell the screen before the user types.
    """
    try:
        client = _build_client()
    except anthropic.AnthropicError as exc:
        raise AssistantUnavailable(NO_CREDENTIALS) from exc
    if not (client.api_key or client.auth_token or getattr(client, "_token_cache", None) is not None):
        getattr(_build_client, "cache_clear", lambda: None)()  # pick up a key set later without restarting
        raise AssistantUnavailable(NO_CREDENTIALS)
    return client


def _tool_label(name: str, args: Any) -> str:
    args = args if isinstance(args, dict) else {}
    if name == "get_columns":
        return f"열 확인: {args.get('category', '?')} · {args.get('sheet', '?')}"
    if name == "preview":
        return "미리보기 실행"
    if name == "propose_job":
        return "명세 제안"
    return name


def _tool_detail(name: str, content: str, is_error: bool) -> str:
    if is_error:
        return content[:300]
    if name == "preview":
        data = json.loads(content)
        return " · ".join(f"{s['title']} {s['row_count']}행" for s in data["sheets"])
    if name == "get_columns":
        return f"열 {len(json.loads(content)['columns'])}개"
    return ""


def chat_turn(messages: list[dict[str, Any]], text: str, job: dict[str, Any] | None, schema: dict[str, Any],
              files: list[SourceFile], districts: list[str], client: Any = None,
              save: Any = None) -> Iterator[dict[str, Any]]:
    """Yield screen events; `messages` is extended in place and `save()` is called after every append."""
    save = save or (lambda: None)
    client = client or get_client()
    messages.append({"role": "user", "content": user_turn(text, job, schema if not messages else None)})
    save()

    proposals: list[tuple[Job, str]] = []
    json_retries = 0
    steps = 0
    while steps < MAX_STEPS:
        steps += 1
        try:
            with client.beta.messages.stream(
                model=MODEL,
                max_tokens=32000,
                system=SYSTEM_PROMPT,
                tools=TOOLS,
                messages=messages,
                output_config={"effort": EFFORT},
                cache_control={"type": "ephemeral"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            ) as stream:
                for event in stream:
                    if event.type == "text":
                        yield {"type": "text", "text": event.text}
                final = stream.get_final_message()
            json_retries = 0
        except ValueError:
            # tool input JSON the SDK could not parse at all: no complete tool_use to answer, re-issue the turn
            json_retries += 1
            if json_retries > MAX_JSON_RETRIES:
                yield {"type": "error", "message": "도우미 응답을 읽지 못했어요. 다시 시도해 주세요."}
                return
            continue
        except anthropic.AuthenticationError:
            yield {"type": "error", "message": "Claude API 키가 올바르지 않아요."}
            return
        except anthropic.RateLimitError:
            yield {"type": "error", "message": "요청이 너무 많아요. 잠시 뒤 다시 시도해 주세요."}
            return
        except anthropic.APIStatusError as exc:
            yield {"type": "error", "message": f"Claude API 오류 ({exc.status_code}): {exc.message}"}
            return
        except anthropic.APIConnectionError:
            yield {"type": "error", "message": "Claude API에 연결하지 못했어요. 네트워크를 확인해 주세요."}
            return
        except TypeError as exc:
            if "authentication" not in str(exc):
                raise
            yield {"type": "error", "message": NO_CREDENTIALS}
            return

        messages.append({"role": "assistant", "content": [b.to_dict() for b in final.content]})
        save()

        if final.stop_reason == "pause_turn":
            continue
        if final.stop_reason == "refusal":
            yield {"type": "text", "text": "\n(이 요청은 처리할 수 없었어요.)"}
            break

        tool_uses = [b for b in final.content if b.type == "tool_use"]
        if not tool_uses:
            break

        results = []
        for block in tool_uses:
            if final.stop_reason == "max_tokens":
                # a truncated tool input still parses; never run it, but answer it so the history stays valid
                results.append({"type": "tool_result", "tool_use_id": block.id, "is_error": True,
                                "content": "응답이 길이 제한에 걸려 입력이 잘렸어요."})
                continue
            yield {"type": "tool", "name": block.name, "label": _tool_label(block.name, block.input)}
            content, is_error = run_tool(block.name, block.input, schema, files, districts,
                                         lambda j, s: proposals.append((j, s)))
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": content, "is_error": is_error})
            yield {"type": "tool_done", "name": block.name, "ok": not is_error,
                   "detail": _tool_detail(block.name, content, is_error)}
        messages.append({"role": "user", "content": results})
        save()
        if final.stop_reason == "max_tokens":
            yield {"type": "error", "message": "응답이 너무 길어 중간에 끊겼어요. 지시를 나눠서 보내 주세요."}
            return
    else:
        yield {"type": "error", "message": "도우미가 정해진 단계 안에 끝내지 못했어요. 지시를 더 구체적으로 써 주세요."}

    if proposals:
        job_obj, summary = proposals[-1]
        yield {"type": "proposal", "job": job_obj.model_dump(), "summary": summary}
    yield {"type": "done"}
