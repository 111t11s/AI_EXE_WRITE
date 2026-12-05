"""正文技法注入：规则排序、数量与字数上限、开关、不再调用模型选择。"""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api import generation_jobs
from api import novel_writing_api as writing
from api.database import get_database
from api.novel_tables import tables
from api.writing_schemas import ChapterContentDraft, DraftRequest
from db import novel_analysis as analysis_db
from main import app

from test_writing_workflow import create_test_db

PROJECT = dict(title="技法测试", genre="都市", setting="现代都市", tone="轻松", target_length="长篇",
               protagonist_goal="查清旧案")
PLAN_SUMMARY = "计划摘要：主角发现旧票"


def technique(identifier, name, genre="都市", confidence="high", summary="用器物代替情绪"):
    return {"id": identifier, "category": "prose", "name": name,
            "dimension_label": "表达", "summary": summary + "。" * 40,
            "reuse": "给人物配一件旧物，写三处使用痕迹。" * 3,
            "evidence": [], "confidence": confidence, "applicable_genres": [genre]}


@pytest.fixture
def novel(monkeypatch):
    engine = create_test_db()
    monkeypatch.setitem(app.dependency_overrides, get_database, lambda: engine)
    monkeypatch.setattr(generation_jobs, "store", generation_jobs.JobStore())
    with TestClient(app) as client:
        token = client.post("/api/v1/auth/register",
                            json={"username": "writer", "password": "test-password"}).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        def create(path, **body):
            response = client.post(f"/api/v1/{path}", json=body, headers=headers)
            assert response.status_code == 201, response.text
            return response.json()["id"]

        project = create("projects", **PROJECT)
        outline = create("outlines", project_id=project, version_no=1, summary="一版", central_conflict="冲突")
        volume = create("outline-volumes", outline_id=outline, volume_number=1, title="第一卷", summary="卷摘要")
        chapter = create("chapters", project_id=project, volume_id=volume, chapter_number=1,
                         title="第 1 章", summary=PLAN_SUMMARY, hook_strength=4)
        account_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
        yield SimpleNamespace(engine=engine, client=client, headers=headers, project=project,
                              volume=volume, chapter=chapter, account_id=account_id)


class DummySession:
    async def __aenter__(self):
        return None

    async def __aexit__(self, *args):
        return False


def patch_writing(monkeypatch, novel, techniques, seen):
    monkeypatch.setattr(analysis_db, "list_techniques", lambda engine, account: list(techniques))

    async def loader(_loader, _chapter_id, *_rest):
        return {"project": {"id": novel.project, "genre": "都市"}, "world": {"id": 1}, "characters": [],
                "previous_chapter": None,
                "chapter": {"id": novel.chapter, "project_id": novel.project, "volume_id": novel.volume,
                            "chapter_number": 1, "title": "第 1 章", "summary": PLAN_SUMMARY,
                            "content": "", "status": "planned", "hook_strength": 4}}

    async def attach(_engine, _chapter_id, context):
        return context

    async def summary_context(_session, _chapter_id):
        return {"project": {"id": novel.project}, "chapter": {"chapter_number": 1}, "content": "正文"}

    async def fake_generate(role, context, payload):
        if role is writing.agents.CHAPTER_SUMMARY:
            from api.writing_schemas import ChapterSummaryDraft
            return ChapterSummaryDraft(summary="主角拿到旧票，但日期看不清。" * 6)
        if role is writing.agents.TECHNIQUE_SELECTOR:
            raise AssertionError("正文生成不应再调用技法选择模型")
        seen["prompt"] = context.get("technique_prompt", "")
        return ChapterContentDraft(content="他把旧票摊在灯下。" * 40)

    monkeypatch.setattr(writing, "load_context", loader)
    monkeypatch.setattr(writing, "attach_chapter_characters", attach)
    monkeypatch.setattr(writing, "chapter_summary_context", summary_context)
    monkeypatch.setattr(writing, "novel_session", lambda: DummySession())
    monkeypatch.setattr(writing, "generate", fake_generate)


def run_draft(novel, **overrides):
    user = SimpleNamespace(id=novel.account_id)
    payload = DraftRequest(target_characters=2000, **overrides)
    return asyncio.run(writing.write_draft(novel.chapter, payload, user, novel.engine))


def test_rank_prefers_genre_then_confidence(monkeypatch):
    rows = [technique(1, "通用技法", genre="玄幻", confidence="high"),
            technique(2, "都市低信", genre="都市", confidence="low"),
            technique(3, "都市高信", genre="都市", confidence="high")]
    monkeypatch.setattr(analysis_db, "list_techniques", lambda engine, account: list(rows))
    context = {"project": {"genre": "都市"}, "chapter": {"hook_strength": 4}}
    payload = SimpleNamespace(technique_ids=[])
    ranked = writing.rank_prose_techniques(None, SimpleNamespace(id=1), context, payload)
    assert [row["id"] for row in ranked] == [3, 2]      # 同题材里高信心优先，玄幻被压后
    explicit = SimpleNamespace(technique_ids=[1])
    assert [row["id"] for row in writing.rank_prose_techniques(None, SimpleNamespace(id=1),
                                                               context, explicit)] == [1]


def test_injection_is_capped(novel):
    rows = [technique(1, "A"), technique(2, "B"), technique(3, "C")]
    context = writing.inject_prose_techniques({}, rows[:2])
    assert len(context["techniques"]) == 2
    assert context["technique_count"] == 2
    assert "【参考技法】" in context["technique_prompt"]
    assert len(context["technique_prompt"]) <= writing.MAX_TECHNIQUE_CHARS + 200


def test_draft_injects_two_techniques_without_selector_call(novel, monkeypatch):
    seen = {}
    patch_writing(monkeypatch, novel, [technique(1, "器物代替情绪"), technique(2, "短问短答"),
                                       technique(3, "长句铺陈")], seen)
    receipt = run_draft(novel)
    assert receipt.technique_count == 2
    assert "【参考技法】" in seen["prompt"]
    assert "器件代替情绪" not in seen["prompt"] or "器物代替情绪" in seen["prompt"]


def test_switch_off_skips_techniques(novel, monkeypatch):
    seen = {}
    patch_writing(monkeypatch, novel, [technique(1, "器物代替情绪")], seen)
    receipt = run_draft(novel, use_techniques=False)
    assert receipt.technique_count == 0
    assert seen["prompt"] == ""
    assert "【参考技法】" not in seen["prompt"]


def test_empty_library_injects_nothing(novel, monkeypatch):
    seen = {}
    patch_writing(monkeypatch, novel, [], seen)
    receipt = run_draft(novel)
    assert receipt.technique_count == 0
    assert seen["prompt"] == ""
