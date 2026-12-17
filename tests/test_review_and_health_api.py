"""审读自评门槛与全书体检接口。"""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api import generation_jobs
from api import novel_writing_api as writing
from api.novel_writing_store import load_chapter_check_state, merge_chapter_check_state
from api.database import get_database
from api.writing_schemas import ReviewIssue, ReviewReport, ReviewScores, WritingInput
from main import app

from test_writing_workflow import create_test_db

PROJECT = dict(title="体检测试", genre="都市", setting="现代都市", tone="轻松", target_length="长篇",
               protagonist_goal="查清旧案")
BODY = ("他把旧票摊在灯下。\n\n「日期看不清了。」她说。\n\n"
        "「再想想办法。」他把票收进内袋。\n\n窗外开始下雨。")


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
        volume = create("outline-volumes", outline_id=outline, volume_number=1, title="第一卷", summary="卷摘要",
                        target_word_min=6000, target_word_max=8000)
        first = create("chapters", project_id=project, volume_id=volume, chapter_number=1,
                       title="第 1 章", summary="计划摘要", content=BODY, status="draft",
                       word_count=len(BODY), actual_summary="主角发现日期模糊。")
        second = create("chapters", project_id=project, volume_id=volume, chapter_number=3,
                        title="第 3 章", summary="计划摘要", content="「短。".ljust(700, "字"), status="draft",
                        word_count=700)
        account_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
        yield SimpleNamespace(engine=engine, client=client, headers=headers, project=project,
                              volume=volume, account_id=account_id, first=first, second=second)


def test_review_scores_are_exposed(novel, monkeypatch):
    async def loader(_loader, _chapter_id, *_rest):
        return {"project": {"id": novel.project}, "world": {"id": 1}, "characters": [],
                "previous_chapter": None,
                "chapter": {"id": novel.first, "project_id": novel.project, "volume_id": novel.volume,
                            "chapter_number": 1, "title": "第 1 章", "summary": "计划摘要",
                            "content": BODY, "status": "draft"}}

    async def fake_generate(role, context, payload):
        return ReviewReport(verdict="ready", summary="整体可用。",
                            issues=[ReviewIssue(severity="minor", evidence="他把旧票摊在灯下。",
                                                suggestion="可加一个动作细节。")],
                            scores=ReviewScores(opening=8, plot=8, character=8, dialogue=8,
                                                suspense=8, rhythm=8, showing=8, language=8))

    monkeypatch.setattr(writing, "load_context", loader)
    monkeypatch.setattr(writing, "generate", fake_generate)
    user = SimpleNamespace(id=novel.account_id)
    report = __import__("asyncio").run(writing.review_chapter(novel.first, WritingInput(), user, novel.engine))
    assert report.verdict == "ready"
    assert report.scores.total == 64
    assert isinstance(report.checks, list)
    assert load_chapter_check_state(novel.engine, novel.first)["review"]["report"]["verdict"] == "ready"


def test_low_score_forces_revise(novel, monkeypatch):
    async def loader(_loader, _chapter_id, *_rest):
        return {"project": {"id": novel.project}, "world": {"id": 1}, "characters": [],
                "previous_chapter": None,
                "chapter": {"id": novel.first, "project_id": novel.project, "volume_id": novel.volume,
                            "chapter_number": 1, "title": "第 1 章", "summary": "计划摘要",
                            "content": BODY, "status": "draft"}}

    async def fake_generate(role, context, payload):
        return ReviewReport(verdict="ready", summary="还行。", issues=[],
                            scores=ReviewScores(opening=5, plot=5, character=5, dialogue=5,
                                                suspense=5, rhythm=5, showing=5, language=5))

    monkeypatch.setattr(writing, "load_context", loader)
    monkeypatch.setattr(writing, "generate", fake_generate)
    user = SimpleNamespace(id=novel.account_id)
    report = __import__("asyncio").run(writing.review_chapter(novel.first, WritingInput(), user, novel.engine))
    assert report.verdict == "revise"
    assert "40/80" in report.summary


def test_health_endpoint_reports_findings(novel):
    response = novel.client.get(f"/api/v1/writing/projects/{novel.project}/health", headers=novel.headers)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["stats"]["chapters"] == 2 and report["stats"]["written"] == 2
    kinds = {row["kind"] for row in report["findings"]}
    assert {"numbering", "quote", "summary"} <= kinds      # 缺第 2 章、引号坏、第 3 章没摘要
    checks = {row["key"]: row["level"] for row in report["checks"]}
    assert checks["numbering"] == "fix" and checks["quote"] == "fix"
    assert checks["words"] in {"pass", "advise", "fix"}


def test_health_reads_opening_and_hook_shape_fields(novel):
    patched = novel.client.patch(f"/api/v1/chapters/{novel.first}", headers=novel.headers,
                                 json={"opening_type": "scene", "hook_type": "twist"})
    assert patched.status_code == 200, patched.text
    report = novel.client.get(f"/api/v1/writing/projects/{novel.project}/health",
                              headers=novel.headers).json()
    shape_first = [row for row in report["findings"]
                   if row["kind"] == "shape" and row.get("chapter") == 1]
    assert shape_first == []


def test_review_uses_saved_target_range_when_volume_has_no_budget(novel, monkeypatch):
    merge_chapter_check_state(novel.engine, novel.first, word_range={"min": 1, "max": 2})
    monkeypatch.setattr(writing, "chapter_word_range", lambda *args: None)

    async def loader(_loader, _chapter_id, *_rest):
        return {"project": {"id": novel.project}, "world": {"id": 1}, "characters": [],
                "previous_chapter": None,
                "chapter": {"id": novel.first, "project_id": novel.project, "volume_id": novel.volume,
                            "chapter_number": 1, "title": "第 1 章", "summary": "计划摘要",
                            "content": BODY, "status": "draft"}}

    async def fake_generate(role, context, payload):
        return ReviewReport(verdict="ready", summary="整体可用。", issues=[], scores=None)

    monkeypatch.setattr(writing, "load_context", loader)
    monkeypatch.setattr(writing, "generate", fake_generate)
    user = SimpleNamespace(id=novel.account_id)
    report = __import__("asyncio").run(writing.review_chapter(
        novel.first, WritingInput(), user, novel.engine))
    assert any(check.code == "word_range" for check in report.checks)
