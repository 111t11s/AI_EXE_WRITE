"""一致性核对按章节所属分卷自动匹配大纲（前端不再手动指定大纲）。"""

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from api import generation_jobs
from api.database import get_database
from api.novel_consistency_api import resolve_outline, resolve_outline_id
from api.writing_schemas import ConsistencyRequest
from main import app
from test_writing_workflow import create_test_db


PROJECT = dict(title="测试小说", genre="都市", setting="现代都市", tone="轻松", target_length="长篇",
               protagonist_goal="守住小店")


@pytest.fixture
def library(monkeypatch):
    """两个大纲版本各一卷，外加一个未绑定分卷的章节。"""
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
        old = create("outlines", project_id=project, version_no=1, summary="一版", central_conflict="冲突")
        new = create("outlines", project_id=project, version_no=2, summary="二版", central_conflict="冲突")
        old_volume = create("outline-volumes", outline_id=old, volume_number=1, title="第一卷", summary="卷摘要")
        new_volume = create("outline-volumes", outline_id=new, volume_number=1, title="新第一卷", summary="卷摘要")
        old_chapter = create("chapters", project_id=project, volume_id=old_volume, chapter_number=1, content="正" * 120)
        new_chapter = create("chapters", project_id=project, volume_id=new_volume, chapter_number=2, content="正" * 120)
        loose_chapter = create("chapters", project_id=project, chapter_number=3, content="正" * 120)
    return engine, project, old, new, old_chapter, new_chapter, loose_chapter


def test_outline_follows_the_chapters_volume(library):
    engine, project, old, new, old_chapter, new_chapter, _ = library
    assert resolve_outline_id(engine, project, [old_chapter]) == old
    assert resolve_outline_id(engine, project, [new_chapter]) == new
    assert resolve_outline_id(engine, project, [new_chapter, new_chapter]) == new


def test_unbound_chapters_fall_back_to_the_latest_outline(library):
    engine, project, _, new, _, _, loose_chapter = library
    assert resolve_outline_id(engine, project, [loose_chapter]) == new


def test_mixed_outlines_are_rejected(library):
    engine, project, _, _, old_chapter, new_chapter, _ = library
    with pytest.raises(HTTPException) as error:
        resolve_outline_id(engine, project, [old_chapter, new_chapter])
    assert error.value.status_code == 422


def test_explicit_outline_is_still_honoured(library):
    engine, project, old, _, _, new_chapter, _ = library
    payload = resolve_outline(engine, project, ConsistencyRequest(outline_id=old, chapter_ids=[new_chapter]))
    assert payload.outline_id == old
