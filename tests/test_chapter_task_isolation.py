"""逐章任务隔离：章节规划/批量正文每章一个子任务，互不干扰。"""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api import generation_jobs
from api import novel_writing_api as writing
from api.database import get_database
from api.novel_tables import tables
from api.writing_schemas import ChapterPlan
from main import app

from test_writing_workflow import create_test_db

PROJECT = dict(title="测试小说", genre="都市", setting="现代都市", tone="轻松", target_length="长篇",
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
        volume = create("outline-volumes", outline_id=outline, volume_number=1, title="第一卷",
                        summary="卷摘要", target_word_min=6000, target_word_max=7000)
        yield SimpleNamespace(engine=engine, client=client, headers=headers, project=project,
                              outline=outline, volume=volume)


def fake_context(novel):
    return {
        "project": {"id": novel.project, "title": "测试小说", "genre": "都市"},
        "outline": {"id": novel.outline, "version_no": 1, "summary": "一版", "central_conflict": "冲突",
                    "themes": ""},
        "world": {"id": 1, "summary": "", "rules": ""},
        "volume": {"id": novel.volume, "volume_number": 1, "title": "第一卷", "summary": "卷摘要",
                   "target_word_min": 6000, "target_word_max": 7000, "outline_id": novel.outline},
        "volumes": [], "plot_beats": [], "volume_characters": [], "characters": [],
        "chapter_plan_range": {"first": 1, "missing": [1, 2, 3], "min": 2, "max": 5, "target": 3}, "previous_chapter": None,
        "chapter_plan": None, "previous_chapters": [],
    }


def patch_plan(monkeypatch, novel, failing=()):
    async def loader(*_args, **_kwargs):
        return fake_context(novel)

    calls = []

    async def fake_plan_single(context, index, total, first_number, previous, payload, hint=""):
        calls.append(index)
        if index in failing:
            return None, "校验不通过"
        return ChapterPlan(title=f"第 {first_number + index - 1} 章", summary="内容：" + "推进剧情。" * 30), None

    monkeypatch.setattr(writing, "load_context", loader)
    monkeypatch.setattr(writing, "plan_single_chapter", fake_plan_single)
    return calls


def test_each_chapter_gets_its_own_job(novel, monkeypatch):
    patch_plan(monkeypatch, novel)
    response = novel.client.post(f"/api/v1/writing/volumes/{novel.volume}/chapter-plan",
                                 json={"start_chapter": 1, "chapter_count": 3}, headers=novel.headers)
    assert response.status_code == 201, response.text
    store = generation_jobs.store
    children = [job for job in store.jobs.values() if job.kind == "plan_chapter"]
    assert len(children) == 3
    assert {job.request["chapter_number"] for job in children} == {1, 2, 3}
    assert all(job.status == "completed" for job in children)
    assert {job.title for job in children} == {"章节规划 · 第 1 章", "章节规划 · 第 2 章", "章节规划 · 第 3 章"}


def test_failed_chapter_does_not_stop_others(novel, monkeypatch):
    patch_plan(monkeypatch, novel, failing={2})
    response = novel.client.post(f"/api/v1/writing/volumes/{novel.volume}/chapter-plan",
                                 json={"start_chapter": 1, "chapter_count": 3}, headers=novel.headers)
    assert response.status_code == 201, response.text
    body = response.json()
    assert [row["chapter_number"] for row in body["chapters"]] == [1, 3]
    assert body["failed_count"] == 1
    children = [job for job in generation_jobs.store.jobs.values() if job.kind == "plan_chapter"]
    assert [job.status for job in sorted(children, key=lambda job: job.request["chapter_number"])] == [
        "completed", "failed", "completed"]


def test_child_jobs_bypass_user_concurrency_limit(novel):
    async def scenario():
        store = generation_jobs.store
        for index in range(3):
            store.start(account_id=1, key=f"filler-{index}", kind="outline", title=f"占位{index}",
                        operation=lambda: asyncio.sleep(3600))

        async def noop():
            return {}

        return store.start(account_id=1, key="child-1", kind="plan_chapter",
                           title="章节规划 · 第 1 章", request={"parent_job_id": "parent-id"},
                           operation=noop)

    child = asyncio.run(scenario())
    assert child is not None and child.kind == "plan_chapter"


def test_plan_children_are_listed_in_task_center(novel, monkeypatch):
    patch_plan(monkeypatch, novel)
    novel.client.post(f"/api/v1/writing/volumes/{novel.volume}/chapter-plan",
                      json={"start_chapter": 1, "chapter_count": 2}, headers=novel.headers)
    listing = novel.client.get("/api/v1/generation-jobs", params={"category": "plan"},
                               headers=novel.headers)
    assert listing.status_code == 200, listing.text
    titles = [row["title"] for row in listing.json()["items"]]
    assert "章节规划 · 第 1 章" in titles and "章节规划 · 第 2 章" in titles


def test_batch_draft_creates_one_job_per_chapter(novel, monkeypatch):
    chapters = [{"id": 11, "chapter_number": 1, "title": "第 1 章"},
                {"id": 12, "chapter_number": 2, "title": "第 2 章"}]

    def fake_validate(*_args, **_kwargs):
        return chapters

    async def fake_write_draft(chapter_id, payload, user, engine):
        return SimpleNamespace(word_count=1200, warning="", technique_count=1)

    async def fake_progress(chapter_id, payload, user, engine):
        return SimpleNamespace(updated_count=2, warning="")

    monkeypatch.setattr(writing, "validate_batch_chapters", fake_validate)
    monkeypatch.setattr(writing, "write_draft", fake_write_draft)
    monkeypatch.setattr(writing, "analyze_character_progress", fake_progress)
    user = SimpleNamespace(id=1)
    receipt = asyncio.run(writing.write_batch_drafts(
        novel.project, writing.BatchDraftRequest(chapter_ids=[11, 12]), user, novel.engine))
    children = [job for job in generation_jobs.store.jobs.values() if job.kind == "draft_chapter"]
    assert len(children) == 2
    assert all(job.status == "completed" for job in children)
    assert receipt.completed_count == 2 and receipt.failed_count == 0
    assert {job.request["chapter_number"] for job in children} == {1, 2}


def test_plan_honors_explicit_chapter_count(novel, monkeypatch):
    """续写指定章数：即使分卷有字数预算，也按用户给的章数规划。"""
    patch_plan(monkeypatch, novel)
    response = novel.client.post(f"/api/v1/writing/volumes/{novel.volume}/chapter-plan",
                                 json={"start_chapter": 1, "chapter_count": 2}, headers=novel.headers)
    assert response.status_code == 201, response.text
    body = response.json()
    assert [row["chapter_number"] for row in body["chapters"]] == [1, 2]
    children = [job for job in generation_jobs.store.jobs.values() if job.kind == "plan_chapter"]
    assert len(children) == 2