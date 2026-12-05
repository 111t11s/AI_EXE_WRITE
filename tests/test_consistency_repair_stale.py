"""修复时正文已变化：默认拒绝，允许时按当前正文修复并在回执里提示复核。"""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from api import generation_jobs
from api import novel_consistency_api as consistency
from api.database import get_database
from api.novel_tables import tables
from api.writing_schemas import ChapterContentDraft, WritingInput
from main import app

from test_writing_workflow import create_test_db

PROJECT = dict(title="修复过期测试", genre="都市", setting="现代都市", tone="轻松", target_length="长篇",
               protagonist_goal="查清旧案")
OLD = "他把旧票摊在灯下。「日期看不清了。」她说。" * 20
NEW = "他把旧票摊在灯下。「日期看不清了。」她低声说，又补了一句。" * 20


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
        chapter = create("chapters", project_id=project, volume_id=volume, chapter_number=1, title="第 1 章",
                         summary="计划摘要", content=OLD, status="draft", word_count=len(OLD))
        account_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
        yield SimpleNamespace(engine=engine, client=client, headers=headers, project=project,
                              outline=outline, volume=volume, chapter=chapter, account_id=account_id)


def chapter_row(novel):
    with novel.engine.connect() as connection:
        return connection.execute(select(tables["novel_chapter"]).where(
            tables["novel_chapter"].c.id == novel.chapter)).mappings().one()


def stale_report(novel):
    row = chapter_row(novel)
    snapshot = {key: row[key] for key in consistency.CHAPTER_FIELDS}
    fingerprint = consistency.chapter_fingerprint(snapshot)
    # 模拟核对之后正文被改过
    with novel.engine.begin() as connection:
        connection.execute(tables["novel_chapter"].update().where(
            tables["novel_chapter"].c.id == novel.chapter).values(content=NEW))
    return {"outline_id": novel.outline,
            "chapters": [{"chapter_id": novel.chapter, "chapter_number": 1, "title": "第 1 章"}],
            "chapter_fingerprints": {str(novel.chapter): fingerprint},
            "issues": []}


def test_validate_rejects_stale_by_default(novel):
    report = stale_report(novel)
    with pytest.raises(HTTPException) as error:
        consistency.validate_repair_chapters(novel.engine, novel.project, report, novel.account_id)
    assert error.value.status_code == 409
    assert "重新核对" in error.value.detail


def test_validate_allows_stale_and_reports_chapters(novel):
    report = stale_report(novel)
    rows, stale = consistency.validate_repair_chapters(
        novel.engine, novel.project, report, novel.account_id, allow_stale=True)
    assert [row["id"] for row in rows] == [novel.chapter]
    assert stale == [1]


def test_repair_issue_force_updates_and_warns(novel, monkeypatch):
    report = stale_report(novel)
    approved = {"severity": "major", "category": "plot", "title": "日期对不上",
                "evidence": [{"chapter_id": novel.chapter, "chapter_number": 1, "quote": "「日期看不清了。」"}],
                "basis": {"kind": "character", "record_id": 1, "field": "summary", "label": "陈默",
                          "quote": "旧票"},
                "explanation": "日期前后不一致", "suggestion": "改成本章能确认的日期"}

    async def loader(_loader, _chapter_id, *_rest):
        row = chapter_row(novel)
        return {"project": {"id": novel.project}, "world": {"id": 1, "summary": "", "rules": ""},
                "characters": [{"id": 1, "name": "陈默", "summary": "旧票是他的"}],
                "chapter": dict(row), "selected_chapters": [dict(row)], "volumes": [],
                "foreshadows": [], "character_relationships": [], "faction": [],
                "region": [], "power_system": [], "power_ranks": [], "cheat_system": [],
                "outline": {"id": novel.outline, "version_no": 1, "summary": "一版", "central_conflict": "冲突"}}

    async def fake_generate(role, context, payload):
        return ChapterContentDraft(content="他收起旧票，把日期抄在纸上。" * 30)

    monkeypatch.setattr(consistency, "load_context", loader)
    monkeypatch.setattr(consistency, "generate", fake_generate)
    user = SimpleNamespace(id=novel.account_id)
    receipt, fingerprints = asyncio.run(consistency.repair_issue(
        novel.engine, novel.project, report, approved, user, allow_stale=True))
    assert receipt["completed_count"] == 1
    assert "第 1 章在核对后已修改" in receipt["warning"]
    assert str(novel.chapter) in fingerprints
    assert chapter_row(novel)["content"].startswith("他收起旧票")
