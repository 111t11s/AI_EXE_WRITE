"""按章节区间拆解：取本书正文，沿用小说拆解的五维报告。"""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from api import generation_jobs
from api import novel_writing_api as writing
from api.database import get_database
from main import app

from test_writing_workflow import create_test_db

PROJECT = dict(title="区间拆解测试", genre="都市", setting="现代都市", tone="轻松", target_length="长篇",
               protagonist_goal="查清旧案")
BODY = "他把旧票摊在灯下。「日期看不清了。」她说。" * 12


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
        for number in (1, 2, 3):
            create("chapters", project_id=project, volume_id=volume, chapter_number=number,
                   title=f"第 {number} 章", summary="计划", content=BODY, status="draft", word_count=len(BODY))
        account_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
        yield SimpleNamespace(engine=engine, client=client, headers=headers, project=project,
                              outline=outline, volume=volume, account_id=account_id)


def patch_store(monkeypatch):
    captured = {}

    class FakeStore:
        def start(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(summary=lambda: {"id": "job-range", "status": "running"})

    monkeypatch.setattr(writing.generation_jobs, "store", FakeStore())
    return captured


def test_range_analysis_collects_chapters_and_uses_analysis_agent(novel, monkeypatch):
    captured = patch_store(monkeypatch)
    calls = {}

    async def fake_analyze(documents, instruction, model, account_id, engine):
        calls.update(documents=documents, instruction=instruction, model=model)
        return {"overview": "已拆解"}

    monkeypatch.setattr("api.novel_analysis_api.analyze_documents", fake_analyze)
    user = SimpleNamespace(id=novel.account_id)
    payload = writing.RangeAnalysisRequest(start_chapter=2, end_chapter=3)
    receipt = asyncio.run(writing.start_range_analysis(novel.project, payload, user, novel.engine))
    assert receipt["id"] == "job-range"
    assert captured["kind"] == "analysis" and "第 2–3 章" in captured["title"]
    result = asyncio.run(captured["operation"]())
    assert result["overview"] == "已拆解"
    text = calls["documents"][0]["text"]
    assert "第 2 章" in text and "第 3 章" in text and "第 1 章" not in text
    assert "五个维度" in calls["instruction"]


def test_range_analysis_rejects_empty_range(novel, monkeypatch):
    patch_store(monkeypatch)
    user = SimpleNamespace(id=novel.account_id)
    payload = writing.RangeAnalysisRequest(start_chapter=10, end_chapter=12)
    with pytest.raises(HTTPException) as error:
        asyncio.run(writing.start_range_analysis(novel.project, payload, user, novel.engine))
    assert error.value.status_code == 422
    assert "没有已保存正文" in error.value.detail


def test_range_analysis_rejects_too_long_range(novel, monkeypatch):
    patch_store(monkeypatch)
    monkeypatch.setattr(writing, "MAX_RANGE_ANALYSIS_CHARS", 100)
    user = SimpleNamespace(id=novel.account_id)
    payload = writing.RangeAnalysisRequest(start_chapter=1, end_chapter=3)
    with pytest.raises(HTTPException) as error:
        asyncio.run(writing.start_range_analysis(novel.project, payload, user, novel.engine))
    assert error.value.status_code == 422
    assert "超过单次拆解上限" in error.value.detail
