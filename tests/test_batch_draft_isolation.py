"""批量正文生成：单章失败只跳过该章，不影响整批；全部失败才 502。"""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from api import generation_jobs
from api import novel_writing_api as writing
from api.database import get_database
from api.writing_schemas import BatchDraftRequest, ChapterContentDraft, CharacterProgressAnalysis
from main import app

from test_writing_workflow import create_test_db

PROJECT = dict(title="批量隔离测试", genre="都市", setting="现代都市", tone="轻松", target_length="长篇",
               protagonist_goal="守住小店")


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
        chapter_ids = [create("chapters", project_id=project, volume_id=volume, chapter_number=number,
                              title=f"第 {number} 章", summary="计划摘要") for number in (1, 2, 3)]
        account_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
        yield SimpleNamespace(engine=engine, client=client, headers=headers, project=project,
                              volume=volume, chapter_ids=chapter_ids, account_id=account_id)


def patch_generation(monkeypatch, novel, fake_generate):
    """绕开 MCP 与真实模型：按章号返回资料，正文由 fake_generate 决定成功或失败。"""
    numbers = {chapter_id: index + 1 for index, chapter_id in enumerate(novel.chapter_ids)}

    async def loader(_loader, chapter_id, *_rest):
        number = numbers[chapter_id]
        return {"project": {"id": novel.project, "title": PROJECT["title"]},
                "world": {"id": 1, "summary": "", "rules": ""},
                "characters": [], "previous_chapter": None,
                "chapter": {"id": chapter_id, "project_id": novel.project, "volume_id": novel.volume,
                            "chapter_number": number, "title": f"第 {number} 章", "summary": "计划摘要",
                            "content": "", "status": "planned"}}

    async def attach(_engine, _chapter_id, context):
        return context

    monkeypatch.setattr(writing, "load_context", loader)
    monkeypatch.setattr(writing, "attach_chapter_characters", attach)
    monkeypatch.setattr(writing, "generate", fake_generate)


def run_batch(novel, ids):
    user = SimpleNamespace(id=novel.account_id)
    return asyncio.run(writing.write_batch_drafts(
        novel.project, BatchDraftRequest(chapter_ids=ids, target_characters=2000), user, novel.engine))


def test_one_failed_chapter_does_not_stop_the_batch(novel, monkeypatch):
    attempts = []

    async def fake_generate(role, context, payload):
        if role is writing.agents.CHARACTER_PROGRESS:
            return CharacterProgressAnalysis(character_updates=[])
        number = context["chapter"]["chapter_number"]
        attempts.append(number)
        if number == 2:
            raise HTTPException(502, "模型返回空内容")
        return ChapterContentDraft(content="他把信折好，塞进内袋。" * 60)

    patch_generation(monkeypatch, novel, fake_generate)
    receipt = run_batch(novel, novel.chapter_ids)
    assert receipt.completed_count == 2
    assert receipt.failed_count == 1
    assert "第 2 章" in receipt.warning
    assert attempts == [1, 2, 3]        # 第 3 章仍然执行了


def test_all_chapters_failing_raises(novel, monkeypatch):
    async def fake_generate(role, context, payload):
        raise HTTPException(502, "模型返回空内容")

    patch_generation(monkeypatch, novel, fake_generate)
    with pytest.raises(HTTPException) as error:
        run_batch(novel, novel.chapter_ids[:2])
    assert error.value.status_code == 502
    assert "均未生成成功" in error.value.detail


def test_batch_schedules_one_full_consistency_after_children(novel, monkeypatch):
    child_calls, scheduled = [], []

    async def fake_write_draft(chapter_id, payload, user, engine, *, auto_outline=True):
        child_calls.append((chapter_id, auto_outline))
        return SimpleNamespace(warning="", word_count=2000)

    async def fake_progress(*args, **kwargs):
        return SimpleNamespace(updated_count=0, warning="")

    async def fake_schedule(project_id, chapter_id, user, engine, *, force=False):
        scheduled.append((project_id, chapter_id, force))

    monkeypatch.setattr(writing, "write_draft", fake_write_draft)
    monkeypatch.setattr(writing, "analyze_character_progress", fake_progress)
    monkeypatch.setattr(writing, "schedule_auto_consistency", fake_schedule)
    receipt = run_batch(novel, novel.chapter_ids)
    assert receipt.completed_count == 3
    assert child_calls == [(chapter_id, False) for chapter_id in novel.chapter_ids]
    assert len(scheduled) == 1 and scheduled[0][0] == novel.project and scheduled[0][2] is True
