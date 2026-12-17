"""深度思考开关：请求参数、ContextVar 传递与思考内容上限。"""

import asyncio

from agents import llm_streaming
from agents import writing_agents as agents
from agents.llm_streaming import THINKING_MODE, collect_chat_text, thinking_request_params
from api import novel_writing_api as writing
from api.writing_schemas import DraftRequest, OutlineRequest


def test_thinking_request_params_follow_context_var():
    assert thinking_request_params() == {}
    token = THINKING_MODE.set(False)
    try:
        assert thinking_request_params() == {"extra_body": {"enable_thinking": False}}
    finally:
        THINKING_MODE.reset(token)
    token = THINKING_MODE.set(True)
    try:
        # 打开开关时显式要求推理；不支持的网关由调用方去掉参数重试。
        assert thinking_request_params() == {"extra_body": {"enable_thinking": True}}
    finally:
        THINKING_MODE.reset(token)


def test_thinking_flag_reaches_agents_without_entering_request(monkeypatch):
    captured = {}

    def fake_generate(role, context, profile=None):
        captured["request"] = context["request"]
        captured["mode"] = THINKING_MODE.get()
        return "ok"

    monkeypatch.setattr(agents, "generate", fake_generate)
    result = asyncio.run(writing.generate(agents.DRAFT, {"chapter": {"id": 1}},
                                          DraftRequest(thinking=False, instruction="写慢一点",
                                                       target_characters=1500)))
    assert result == "ok"
    assert captured["mode"] is False
    assert "thinking" not in captured["request"]
    assert "target_characters" not in captured["request"]
    assert captured["request"]["instruction"] == "写慢一点"


def test_thinking_defaults_to_unset(monkeypatch):
    captured = {}

    def fake_generate(role, context, profile=None):
        captured["mode"] = THINKING_MODE.get()
        captured["request"] = context["request"]
        return "ok"

    monkeypatch.setattr(agents, "generate", fake_generate)
    asyncio.run(writing.generate(agents.OUTLINE, {}, OutlineRequest()))
    assert captured["mode"] is None
    assert "thinking" not in captured["request"]


def test_forwarded_thinking_is_capped():
    limit = llm_streaming.THINKING_CHAR_LIMIT
    emitted = []

    def listener(event, data):
        emitted.append((event, data.get("text", "")))

    chunks = [{"choices": [{"delta": {"reasoning_content": "思" * 1000}}]} for _ in range(limit // 1000 + 5)]
    chunks.append({"choices": [{"delta": {"content": "正文"}}]})
    token = llm_streaming.GENERATION_EVENTS.set(listener)
    try:
        result = collect_chat_text(chunks)
    finally:
        llm_streaming.GENERATION_EVENTS.reset(token)
    assert result == "正文"
    forwarded = sum(len(text) for event, text in emitted if event == "thinking")
    assert forwarded <= limit + 1000      # 只在超过上限前转发，最多多出一片
    assert sum(len(text) for event, text in emitted if event == "delta") == 2
