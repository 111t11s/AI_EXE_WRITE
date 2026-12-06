"""体检修复：把体检结论交给模型按章改写，而不是只标记已处理。"""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from api import generation_jobs
from api import novel_writing_api as writing
from api.database import get_database
from api.novel_tables import tables
from api.writing_schemas import HealthFixDraft
from main import app

from test_writing_workflow import create_test_db

PROJECT = dict(title="体检修复测试", genre="都市", setting="现代都市", tone="轻松", target_length="长篇",
               protagonist_goal="查清旧案")
BAD = "他把伞靠在门边。「回来了？阿婆隔着门问。他应了一声。\n" * 3
FIXED = "他把伞靠在门边。「回来了？」阿婆隔着门问。他应了一声。\n" * 3


@pytest.fixture
def novel(monkeypatch):
    engine = create_test_db()
    monkeypatch.setitem(app.dependency_overrides, get_database, lambda: engine)
    monkeypatch.setattr(generation_jobs, "store", generation_jobs.JobStore())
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
                         summary="计划", content=BAD, status="draft", word_count=200)
        account_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
        yield SimpleNamespace(engine=engine, client=client, headers=headers, project=project,
                              outline=outline, volume=volume, chapter=chapter, account_id=account_id)


def patch_generation(monkeypatch, novel, artifact):
    async def loader(_loader, _chapter_id, *_rest):
        row = chapter_row(novel)
        return {"project": {"id": novel.project}, "world": {"id": 1, "summary": "", "rules": ""},
                "characters": [], "previous_chapter": None, "chapter": dict(row),
                "selected_chapters": [dict(row)], "volumes": [], "foreshadows": []}

    async def attach(_engine, _chapter_id, context):
        return context

    async def attach_facts(_engine, context):
        return context

    async def fake_generate(role, context, payload):
        assert role is writing.agents.HEALTH_FIX
        assert context["health_issues"][0]["kind"] == "quote"
        return artifact

    monkeypatch.setattr(writing, "load_context", loader)
    monkeypatch.setattr(writing, "attach_chapter_characters", attach)
    monkeypatch.setattr(writing, "attach_project_facts", attach_facts)
    monkeypatch.setattr(writing, "generate", fake_generate)


def chapter_row(novel):
    with novel.engine.connect() as connection:
        return connection.execute(select(tables["novel_chapter"]).where(
            tables["novel_chapter"].c.id == novel.chapter)).mappings().one()


def item(**overrides):
    row = {"kind": "quote", "level": "fix", "chapter": 1, "chapter_id": None, "detail": "引号不配对"}
    row.update(overrides)
    return writing.HealthFindingRef(**row)


def test_fix_rewrites_chapter_and_reports_notes(novel, monkeypatch):
    artifact = HealthFixDraft(content=FIXED * 5, notes=["补全了对话引号"])
    patch_generation(monkeypatch, novel, artifact)
    user = SimpleNamespace(id=novel.account_id)
    payload = writing.HealthFixRequest(items=[item(chapter_id=novel.chapter)])
    receipt = asyncio.run(writing.fix_health_findings(novel.project, payload, user, novel.engine))
    assert receipt["fixed_count"] == 1 and receipt["failed_count"] == 0
    assert receipt["chapters"][0]["notes"] == ["补全了对话引号"]
    children = [job for job in generation_jobs.store.jobs.values() if job.kind == "health_fix"]
    assert len(children) == 1 and children[0].status == "completed"
    assert children[0].title.startswith("体检修复 · 第 1 章")
    assert chapter_row(novel)["content"].startswith("他把伞靠在门边。「回来了？」")


def test_unsupported_kinds_only_are_rejected(novel):
    user = SimpleNamespace(id=novel.account_id)
    payload = writing.HealthFixRequest(items=[item(kind="numbering", chapter=None, detail="章号不连续")])
    with pytest.raises(HTTPException) as error:
        asyncio.run(writing.fix_health_findings(novel.project, payload, user, novel.engine))
    assert error.value.status_code == 422
    assert "没有可自动修复" in error.value.detail


def test_mixed_kinds_fix_supported_and_warn_about_others(novel, monkeypatch):
    patch_generation(monkeypatch, novel, HealthFixDraft(content=FIXED * 5, notes=["补全引号"]))
    user = SimpleNamespace(id=novel.account_id)
    payload = writing.HealthFixRequest(items=[
        item(kind="numbering", chapter=None, detail="章号不连续"),
        item(chapter_id=novel.chapter, detail="引号不配对"),
    ])
    receipt = asyncio.run(writing.fix_health_findings(novel.project, payload, user, novel.engine))
    assert receipt["fixed_count"] == 1
    assert any("暂不支持自动修复" in warning for warning in receipt["warnings"])


def test_findings_without_chapter_id_are_skipped(novel):
    user = SimpleNamespace(id=novel.account_id)
    payload = writing.HealthFixRequest(items=[item(chapter_id=None)])
    with pytest.raises(HTTPException):
        asyncio.run(writing.fix_health_findings(novel.project, payload, user, novel.engine))


def test_endpoint_queues_job(novel):
    response = novel.client.post(f"/api/v1/writing/projects/{novel.project}/health/fixes/tasks",
                                 json={"items": [{"kind": "quote", "level": "fix", "chapter": 1,
                                                  "chapter_id": novel.chapter, "detail": "引号不配对"}]},
                                 headers=novel.headers)
    assert response.status_code == 202, response.text
    assert response.json()["kind"] == "health_fix"


def test_health_api_returns_chapter_id_for_findings(novel):
    """回归：load_health_chapters 漏选 id 时前端拿不到 chapter_id，「AI 修复」就点不动。"""
    response = novel.client.get(f"/api/v1/writing/projects/{novel.project}/health", headers=novel.headers)
    assert response.status_code == 200, response.text
    report = response.json()
    rows = [row for row in report["findings"] if row.get("chapter") == 1]
    assert rows, report["findings"]
    assert all(row.get("chapter_id") == novel.chapter for row in rows)
