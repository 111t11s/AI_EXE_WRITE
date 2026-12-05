"""技法反馈闭环：注入记录、审读落地判断、统计更新、排序降权。"""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api import generation_jobs
from api import novel_writing_api as writing
from api.database import get_database
from api.novel_tables import tables
from api.writing_schemas import (ChapterContentDraft, ChapterSummaryDraft, DraftRequest, ReviewReport,
                                 ReviewScores, TechniqueUsage, WritingInput)
from db import novel_analysis as analysis_db
from db.novel_analysis import analysis_technique, novel_analysis
from main import app

from test_writing_workflow import create_test_db

PROJECT = dict(title="反馈测试", genre="都市", setting="现代都市", tone="轻松", target_length="长篇",
               protagonist_goal="查清旧案")
BODY = "他把旧票摊在灯下。「日期看不清了。」她说。" * 30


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
                         title="第 1 章", summary="计划摘要", content=BODY, status="draft",
                         word_count=len(BODY), actual_summary="主角看到旧票。")
        empty = create("chapters", project_id=project, volume_id=volume, chapter_number=2,
                        title="第 2 章", summary="计划摘要二")
        account_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
        yield SimpleNamespace(engine=engine, client=client, headers=headers, project=project,
                              volume=volume, chapter=chapter, empty=empty, account_id=account_id)


def insert_technique(engine, account_id, name, injected=0, adopted=0, genre="都市"):
    with engine.begin() as connection:
        analysis = connection.execute(novel_analysis.insert().values(
            account_id=account_id, file_names="[]", report="{}")).inserted_primary_key[0]
        return connection.execute(analysis_technique.insert().values(
            account_id=account_id, analysis_id=analysis, dimension_key="prose", dimension_label="表达",
            name=name, summary="用器物代替情绪" * 5, reuse="给人物配一件旧物" * 5, evidence="[]",
            confidence="high", applicable_genres='["都市"]', source="standard",
            injected_count=injected, adopted_count=adopted)).inserted_primary_key[0]


def counters(engine, technique_id):
    with engine.begin() as connection:
        row = connection.execute(select(analysis_technique.c.injected_count,
                                        analysis_technique.c.adopted_count).where(
            analysis_technique.c.id == technique_id)).one()
    return tuple(row)


def test_record_adoption_counts_only_injected(novel):
    first = insert_technique(novel.engine, novel.account_id, "器物代替情绪")
    second = insert_technique(novel.engine, novel.account_id, "短问短答")
    usages = [TechniqueUsage(technique_id=first, adopted="yes", evidence="手印"),
              TechniqueUsage(technique_id=999, adopted="yes")]
    adopted = analysis_db.record_technique_adoption(novel.engine, novel.account_id, [first, second], usages)
    assert adopted == 1
    assert counters(novel.engine, first) == (1, 1)
    assert counters(novel.engine, second) == (1, 0)


def test_ranking_demotes_never_adopted(novel):
    dead = insert_technique(novel.engine, novel.account_id, "从不落地", injected=3, adopted=0)
    good = insert_technique(novel.engine, novel.account_id, "落地过", injected=2, adopted=2)
    context = {"project": {"genre": "都市"}, "chapter": {"hook_strength": 3}}
    ranked = writing.rank_prose_techniques(novel.engine, SimpleNamespace(id=novel.account_id),
                                           context, SimpleNamespace(technique_ids=[]))
    assert [row["id"] for row in ranked][0] == good
    assert dead not in [row["id"] for row in ranked][:1]


def test_review_records_usage_and_rejects_unknown_ids(novel, monkeypatch):
    technique_id = insert_technique(novel.engine, novel.account_id, "器物代替情绪")
    with novel.engine.begin() as connection:
        connection.execute(tables["novel_chapter"].update().where(
            tables["novel_chapter"].c.id == novel.chapter).values(technique_ids=[technique_id]))

    async def loader(_loader, _chapter_id, *_rest):
        return {"project": {"id": novel.project}, "world": {"id": 1}, "characters": [],
                "previous_chapter": None,
                "chapter": {"id": novel.chapter, "project_id": novel.project, "volume_id": novel.volume,
                            "chapter_number": 1, "title": "第 1 章", "summary": "计划摘要",
                            "content": BODY, "status": "draft", "technique_ids": [technique_id]}}

    async def fake_generate(role, context, payload):
        assert context["techniques_used"][0]["name"] == "器物代替情绪"
        return ReviewReport(verdict="ready", summary="可用。", issues=[],
                            scores=ReviewScores(opening=8, plot=8, character=8, dialogue=8,
                                                suspense=8, rhythm=8, showing=8, language=8),
                            technique_usage=[TechniqueUsage(technique_id=technique_id, adopted="yes",
                                                            evidence="灯下那只旧票"),
                                             TechniqueUsage(technique_id=999, adopted="yes")])

    monkeypatch.setattr(writing, "load_context", loader)
    monkeypatch.setattr(writing, "generate", fake_generate)
    user = SimpleNamespace(id=novel.account_id)
    report = asyncio.run(writing.review_chapter(novel.chapter, WritingInput(), user, novel.engine))
    assert [usage.technique_id for usage in report.technique_usage] == [technique_id]
    assert report.technique_usage[0].name == "器物代替情绪"
    assert counters(novel.engine, technique_id) == (1, 1)


def test_draft_records_injected_ids(novel, monkeypatch):
    technique_id = insert_technique(novel.engine, novel.account_id, "器物代替情绪")
    seen = {}

    async def loader(_loader, _chapter_id, *_rest):
        return {"project": {"id": novel.project, "genre": "都市"}, "world": {"id": 1}, "characters": [],
                "previous_chapter": None,
                "chapter": {"id": novel.empty, "project_id": novel.project, "volume_id": novel.volume,
                            "chapter_number": 2, "title": "第 2 章", "summary": "计划摘要二",
                            "content": "", "status": "planned", "hook_strength": 3}}

    async def attach(_engine, _chapter_id, context):
        return context

    async def summary_context(_session, _chapter_id):
        return {"project": {"id": novel.project}, "chapter": {"chapter_number": 1}, "content": "正文"}

    async def fake_generate(role, context, payload):
        if role is writing.agents.CHAPTER_SUMMARY:
            return ChapterSummaryDraft(summary="主角看到旧票，日期模糊。" * 8)
        seen["techniques"] = [row["id"] for row in context.get("techniques") or []]
        return ChapterContentDraft(content=BODY)

    monkeypatch.setattr(writing, "load_context", loader)
    monkeypatch.setattr(writing, "attach_chapter_characters", attach)
    monkeypatch.setattr(writing, "chapter_summary_context", summary_context)
    monkeypatch.setattr(writing, "novel_session", lambda: _DummySession())
    monkeypatch.setattr(writing, "generate", fake_generate)
    user = SimpleNamespace(id=novel.account_id)
    asyncio.run(writing.write_draft(novel.empty, DraftRequest(target_characters=2000), user, novel.engine))
    with novel.engine.begin() as connection:
        row = connection.execute(select(tables["novel_chapter"].c.technique_ids).where(
            tables["novel_chapter"].c.id == novel.empty)).one()
    assert row[0] == [technique_id]
    assert seen["techniques"] == [technique_id]


class _DummySession:
    async def __aenter__(self):
        return None

    async def __aexit__(self, *args):
        return False
