"""章节事后摘要：正文写完后生成、落库，并作为下一章的承接摘要。"""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from api import generation_jobs
from api import novel_writing_api as writing
from api import novel_writing_store as store
from api.database import get_database
from api.novel_tables import tables
from api.writing_schemas import ChapterContentDraft, ChapterSummaryDraft, DraftRequest
from main import app

from test_writing_workflow import create_test_db

PROJECT = dict(title="事后摘要测试", genre="都市", setting="现代都市", tone="轻松", target_length="长篇",
               protagonist_goal="守住小店")
PLAN_SUMMARY = "计划摘要：主角发现旧票"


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
                         title="第 1 章", summary=PLAN_SUMMARY)
        account_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
        yield SimpleNamespace(engine=engine, client=client, headers=headers, project=project,
                              volume=volume, chapter=chapter, account_id=account_id)


class DummySession:
    async def __aenter__(self):
        return None

    async def __aexit__(self, *args):
        return False


def patch_draft(monkeypatch, novel, fake_generate):
    async def loader(_loader, _chapter_id, *_rest):
        return {"project": {"id": novel.project}, "world": {"id": 1}, "characters": [],
                "previous_chapter": None,
                "chapter": {"id": novel.chapter, "project_id": novel.project, "volume_id": novel.volume,
                            "chapter_number": 1, "title": "第 1 章", "summary": PLAN_SUMMARY,
                            "content": "", "status": "planned"}}

    async def attach(_engine, _chapter_id, context):
        return context

    async def summary_context(_session, _chapter_id):
        return {"project": {"id": novel.project}, "chapter": {"chapter_number": 1}, "content": "正文"}

    monkeypatch.setattr(writing, "load_context", loader)
    monkeypatch.setattr(writing, "attach_chapter_characters", attach)
    monkeypatch.setattr(writing, "chapter_summary_context", summary_context)
    monkeypatch.setattr(writing, "novel_session", lambda: DummySession())
    monkeypatch.setattr(writing, "generate", fake_generate)


def run_draft(novel):
    user = SimpleNamespace(id=novel.account_id)
    return asyncio.run(writing.write_draft(novel.chapter, DraftRequest(target_characters=2000), user,
                                           novel.engine))


def chapter_row(novel):
    with novel.engine.begin() as connection:
        return connection.execute(select(tables["novel_chapter"]).where(
            tables["novel_chapter"].c.id == novel.chapter)).mappings().one()


def test_summary_is_saved_and_preferred_by_carry_over(novel):
    store.save_chapter_summary(novel.engine, novel.chapter, " 主角拿到了旧票，但没看清日期。 ")
    row = chapter_row(novel)
    assert row["actual_summary"] == "主角拿到了旧票，但没看清日期。"
    brief = writing.chapter_carry_over(dict(row))
    assert brief["summary"] == "主角拿到了旧票，但没看清日期。"
    assert brief["chapter_number"] == 1


def test_carry_over_falls_back_to_plan_summary(novel):
    row = chapter_row(novel)
    assert not row["actual_summary"]
    assert writing.chapter_carry_over(dict(row))["summary"] == PLAN_SUMMARY
    store.save_chapter_summary(novel.engine, novel.chapter, "   ")
    assert writing.chapter_carry_over(dict(chapter_row(novel)))["summary"] == PLAN_SUMMARY


def test_draft_saves_actual_summary(novel, monkeypatch):
    async def fake_generate(role, context, payload):
        if role is writing.agents.CHAPTER_SUMMARY:
            return ChapterSummaryDraft(summary="正文实际发生：主角拿到了旧票，但日期被水浸模糊。" * 5)
        return ChapterContentDraft(content="他把旧票摊在灯下，日期已经看不清了。" * 30)

    patch_draft(monkeypatch, novel, fake_generate)
    receipt = run_draft(novel)
    assert receipt.warning == ""
    assert "日期被水浸模糊" in chapter_row(novel)["actual_summary"]


def test_summary_failure_keeps_draft_and_warns(novel, monkeypatch):
    async def fake_generate(role, context, payload):
        if role is writing.agents.CHAPTER_SUMMARY:
            raise HTTPException(502, "模型返回空内容")
        return ChapterContentDraft(content="他把旧票摊在灯下，日期已经看不清了。" * 30)

    patch_draft(monkeypatch, novel, fake_generate)
    receipt = run_draft(novel)
    row = chapter_row(novel)
    assert row["content"].strip()                     # 正文仍然保存
    assert not row["actual_summary"]
    assert "事后摘要未生成" in receipt.warning
