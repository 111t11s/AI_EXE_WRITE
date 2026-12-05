"""事实矛盾：事后摘要比对已登记事实，写回章节并在体检里报出。"""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api import generation_jobs
from api import novel_writing_api as writing
from api.database import get_database
from api.novel_health import build_health_report
from api.novel_tables import tables
from api.writing_schemas import ChapterContentDraft, ChapterSummaryDraft, DraftRequest, FactConflict
from main import app

from test_writing_workflow import create_test_db

PROJECT = dict(title="事实矛盾测试", genre="都市", setting="现代都市", tone="轻松", target_length="长篇",
               protagonist_goal="查清旧案")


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
                         title="第 1 章", summary="计划摘要")
        account_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
        yield SimpleNamespace(engine=engine, client=client, headers=headers, project=project,
                              volume=volume, chapter=chapter, account_id=account_id)


class DummySession:
    async def __aenter__(self):
        return None

    async def __aexit__(self, *args):
        return False


def patch_summary(monkeypatch, novel, artifact, facts):
    async def loader(_loader, _chapter_id, *_rest):
        return {"project": {"id": novel.project, "genre": "都市"}, "world": {"id": 1}, "characters": [],
                "previous_chapter": None,
                "chapter": {"id": novel.chapter, "project_id": novel.project, "volume_id": novel.volume,
                            "chapter_number": 1, "title": "第 1 章", "summary": "计划摘要",
                            "content": "", "status": "planned"}}

    async def attach(_engine, _chapter_id, context):
        return context

    async def summary_context(_session, _chapter_id):
        return {"project": {"id": novel.project}, "chapter": {"chapter_number": 1},
                "content": "正文", "facts": facts}

    async def fake_generate(role, context, payload):
        if role is writing.agents.CHAPTER_SUMMARY:
            return artifact
        return ChapterContentDraft(content="他把旧票摊在灯下。" * 40)

    monkeypatch.setattr(writing, "load_context", loader)
    monkeypatch.setattr(writing, "attach_chapter_characters", attach)
    monkeypatch.setattr(writing, "chapter_summary_context", summary_context)
    monkeypatch.setattr(writing, "novel_session", lambda: DummySession())
    monkeypatch.setattr(writing, "generate", fake_generate)


def chapter_row(novel):
    with novel.engine.begin() as connection:
        return connection.execute(select(tables["novel_chapter"]).where(
            tables["novel_chapter"].c.id == novel.chapter)).mappings().one()


def test_conflicts_are_saved_and_reported(novel, monkeypatch):
    artifact = ChapterSummaryDraft(
        summary="主角看到旧票，年龄却被写成二十一岁，与前面登记的不一致。" * 4,
        fact_conflicts=[FactConflict(name="主角年龄", fact_value="二十岁", conflict="本章写成二十一岁")])
    patch_summary(monkeypatch, novel, artifact, [{"name": "主角年龄", "value": "二十岁"}])
    user = SimpleNamespace(id=novel.account_id)
    receipt = asyncio.run(writing.write_draft(novel.chapter, DraftRequest(target_characters=2000), user,
                                              novel.engine))
    row = chapter_row(novel)
    assert row["fact_conflicts"] == [{"name": "主角年龄", "fact_value": "二十岁",
                                      "conflict": "本章写成二十一岁"}]
    assert "事实词典有 1 处矛盾" in receipt.warning
    assert "主角年龄" in receipt.warning


def test_no_conflict_clears_column(novel, monkeypatch):
    patch_summary(monkeypatch, novel, ChapterSummaryDraft(summary="主角看到旧票，票面日期被水浸得看不清。" * 6), [])
    user = SimpleNamespace(id=novel.account_id)
    receipt = asyncio.run(writing.write_draft(novel.chapter, DraftRequest(target_characters=2000), user,
                                              novel.engine))
    assert not chapter_row(novel)["fact_conflicts"]
    assert "矛盾" not in receipt.warning


def test_health_reports_fact_conflicts():
    row = {"chapter_number": 3, "title": "第 3 章", "content": "正文" * 400, "word_count": 800,
           "actual_summary": "有摘要", "status": "draft", "opening_type": "scene", "hook_type": "twist",
           "fact_conflicts": [{"name": "旧票日期", "fact_value": "十一年前", "conflict": "本章写成十二年前"}]}
    report = build_health_report([row], [])
    fact = [item for item in report["findings"] if item["kind"] == "fact"]
    assert len(fact) == 1 and fact[0]["level"] == "fix"
    assert "十一年前" in fact[0]["detail"] and "十二年前" in fact[0]["detail"]
    assert "fact" in {check["key"] for check in report["checks"]}
