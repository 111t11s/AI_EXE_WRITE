"""导入的作品只允许拆解分析：生成任务与内容写入都要被拒绝。"""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from api import generation_jobs
from api import import_guard
from api.database import get_database
from main import app

from test_writing_workflow import create_test_db

PROJECT = dict(title="导入限制测试", genre="都市", setting="现代都市", tone="轻松", target_length="长篇",
               protagonist_goal="查清旧案")


@pytest.fixture
def novel(monkeypatch):
    import_guard._cache.clear()
    engine = create_test_db()
    monkeypatch.setitem(app.dependency_overrides, get_database, lambda: engine)
    store = generation_jobs.JobStore()
    store.engine_factory = lambda: engine
    monkeypatch.setattr(generation_jobs, "store", store)
    with TestClient(app) as client:
        token = client.post("/api/v1/auth/register",
                            json={"username": "writer1", "password": "test-password"}).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        def create(path, **body):
            response = client.post(f"/api/v1/{path}", json=body, headers=headers)
            assert response.status_code == 201, response.text
            return response.json()["id"]

        project = create("projects", **PROJECT)
        outline = create("outlines", project_id=project, version_no=1, summary="一版", central_conflict="冲突")
        volume = create("outline-volumes", outline_id=outline, volume_number=1, title="第一卷", summary="卷摘要")
        chapter = create("chapters", project_id=project, volume_id=volume, chapter_number=1, title="第 1 章",
                         summary="计划", content="正文" * 500, status="draft", word_count=1000)
        # 先按普通作品建好数据，再打上导入标记（导入接口内部是直接 SQL 建行，不走 CRUD）。
        marked = client.patch(f"/api/v1/projects/{project}", json={"imported_from": "牧神记.txt"},
                              headers=headers)
        assert marked.status_code == 200, marked.text
        import_guard._cache.clear()
        account_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
        yield SimpleNamespace(engine=engine, client=client, headers=headers, project=project,
                              outline=outline, volume=volume, chapter=chapter, account_id=account_id)


def test_generation_jobs_are_blocked_for_imported_books(novel):
    store = generation_jobs.store

    async def noop():
        return {}

    async def scenario():
        with pytest.raises(HTTPException) as error:
            store.start(account_id=novel.account_id, key="draft-1", kind="draft", title="生成正文",
                        project_id=novel.project, operation=noop)
        assert error.value.status_code == 409
        assert "拆解" in error.value.detail
        # 拆解分析仍然允许
        job = store.start(account_id=novel.account_id, key="analysis-1", kind="analysis", title="拆解",
                          project_id=novel.project, operation=noop)
        assert job.kind == "analysis"
        return job

    job = asyncio.run(scenario())
    asyncio.run(generation_jobs.store.wait(job))


def test_crud_writes_are_blocked_but_trash_is_allowed(novel):
    chapter = novel.client.patch(f"/api/v1/chapters/{novel.chapter}", json={"content": "改过的正文"},
                                 headers=novel.headers)
    assert chapter.status_code == 409, chapter.text
    assert "拆解" in chapter.json()["detail"]

    world = novel.client.post("/api/v1/worlds", json={
        "project_id": novel.project, "summary": "新世界观", "era": "古代"}, headers=novel.headers)
    assert world.status_code == 409

    volume = novel.client.post("/api/v1/outline-volumes", json={
        "outline_id": novel.outline, "volume_number": 2, "title": "第二卷", "summary": "卷摘要"},
        headers=novel.headers)
    assert volume.status_code == 409

    deleted = novel.client.delete(f"/api/v1/chapters/{novel.chapter}", headers=novel.headers)
    assert deleted.status_code == 409

    # 移入回收站属于项目管理，必须还能用
    trashed = novel.client.delete(f"/api/v1/projects/{novel.project}", headers=novel.headers)
    assert trashed.status_code == 204, trashed.text


def test_normal_project_is_unaffected(monkeypatch):
    import_guard._cache.clear()
    engine = create_test_db()
    monkeypatch.setitem(app.dependency_overrides, get_database, lambda: engine)
    store = generation_jobs.JobStore()
    store.engine_factory = lambda: engine
    monkeypatch.setattr(generation_jobs, "store", store)
    with TestClient(app) as client:
        token = client.post("/api/v1/auth/register",
                            json={"username": "writer1", "password": "test-password"}).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        project = client.post("/api/v1/projects", json=PROJECT, headers=headers).json()["id"]
        chapter = client.post("/api/v1/chapters", json={
            "project_id": project, "chapter_number": 1, "title": "第 1 章", "summary": "计划",
            "content": "正文" * 100, "status": "draft"}, headers=headers).json()["id"]

    async def noop():
        return {}

    async def scenario():
        job = store.start(account_id=1, key="draft-ok", kind="draft", title="生成正文",
                          project_id=project, operation=noop)
        return await store.wait(job)

    asyncio.run(scenario())
    patched = client.patch(f"/api/v1/chapters/{chapter}", json={"content": "自建作品可编辑"},
                           headers=headers)
    assert patched.status_code == 200, patched.text
