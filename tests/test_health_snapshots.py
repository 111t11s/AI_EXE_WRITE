"""体检快照：保存、历史、与上次对比、Markdown/JSON 导出。"""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api import generation_jobs
from api.database import get_database
from db.health_reports import diff_reports, render_markdown
from main import app

from test_writing_workflow import create_test_db

PROJECT = dict(title="体检导出", genre="都市", setting="现代都市", tone="轻松", target_length="长篇",
               protagonist_goal="查清旧案")
BODY = "他把旧票摊在灯下。「日期看不清了。」她说。" * 12


def finding(kind, chapter, detail, level="advise"):
    return {"level": level, "kind": kind, "chapter": chapter, "title": kind, "detail": detail}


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
        create("chapters", project_id=project, volume_id=volume, chapter_number=1, title="第 1 章",
               summary="计划摘要", content=BODY, status="draft", word_count=len(BODY))
        account_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
        yield SimpleNamespace(engine=engine, client=client, headers=headers, project=project,
                              volume=volume, account_id=account_id)


def test_diff_reports_tracks_added_and_resolved():
    previous = {"stats": {"chapters": 1, "written": 1, "words": 1000},
                "findings": [finding("quote", 1, "引号不配对"), finding("ending", 1, "章末段偏长")]}
    current = {"stats": {"chapters": 2, "written": 1, "words": 1400},
               "findings": [finding("ending", 1, "章末段偏长"), finding("summary", 2, "没有事后摘要", "note")]}
    diff = diff_reports(previous, current)
    assert diff["stats_delta"]["words"] == 400
    assert diff["added_count"] == 1 and diff["resolved_count"] == 1
    assert diff["added"][0]["kind"] == "summary"
    assert diff["resolved"][0]["kind"] == "quote"
    assert diff["stats_delta"]["chapters"] == 1


def test_markdown_render_contains_sections():
    report = {"stats": {"chapters": 2, "written": 1, "words": 1200, "median": 1200, "dialogue": 30},
              "checks": [{"key": "quote", "name": "引号配对", "level": "fix", "count": 1}],
              "findings": [finding("quote", 1, "引号不配对（「 数量不等）", "fix")]}
    text = render_markdown(report, "测试书", "2026-12-05T10:00:00")
    assert "# 全书体检报告 · 测试书" in text
    assert "| 引号配对 | 必须处理 | 1 |" in text
    assert "引号不配对" in text


def test_snapshot_api_saves_and_compares(novel):
    first = novel.client.post(f"/api/v1/writing/projects/{novel.project}/health/snapshots",
                              headers=novel.headers)
    assert first.status_code == 201, first.text
    body = first.json()
    assert body["snapshot_id"] > 0 and body["previous"] is None
    assert body["diff"]["added_count"] == len(body["report"]["findings"])

    # 新增一章（带问题：缺摘要、内容短），第二次快照应出现新增结论
    novel.client.post("/api/v1/chapters", json={
        "project_id": novel.project, "volume_id": novel.volume, "chapter_number": 2,
        "title": "第 2 章", "summary": "计划", "content": "「短。", "status": "draft", "word_count": 3},
        headers=novel.headers)
    second = novel.client.post(f"/api/v1/writing/projects/{novel.project}/health/snapshots",
                               headers=novel.headers)
    assert second.status_code == 201, second.text
    diff = second.json()["diff"]
    assert second.json()["previous"]["id"] == body["snapshot_id"]
    assert diff["added_count"] >= 1
    assert diff["stats_delta"]["chapters"] == 1

    listing = novel.client.get(f"/api/v1/writing/projects/{novel.project}/health/snapshots",
                               headers=novel.headers)
    assert listing.status_code == 200
    assert len(listing.json()["items"]) == 2
    assert listing.json()["items"][0]["chapters"] == 2


def test_export_markdown_and_json(novel):
    novel.client.post(f"/api/v1/writing/projects/{novel.project}/health/snapshots", headers=novel.headers)
    markdown = novel.client.get(f"/api/v1/writing/projects/{novel.project}/health/export",
                                headers=novel.headers)
    assert markdown.status_code == 200
    assert "text/markdown" in markdown.headers["content-type"]
    assert "attachment" in markdown.headers["content-disposition"]
    assert "# 全书体检报告 · 体检导出" in markdown.text

    payload = novel.client.get(f"/api/v1/writing/projects/{novel.project}/health/export",
                               params={"format": "json"}, headers=novel.headers)
    assert payload.status_code == 200
    assert "application/json" in payload.headers["content-type"]
    assert "stats" in payload.json()

    missing = novel.client.get(f"/api/v1/writing/projects/{novel.project}/health/export",
                               params={"snapshot_id": 999999}, headers=novel.headers)
    assert missing.status_code == 404


def test_snapshot_and_json_export_survive_datetime(novel):
    """一致性核对的时间是 datetime：快照/导出不能因此 500。"""
    import json

    from db.generation_jobs import generation_job
    with novel.engine.begin() as connection:
        connection.execute(generation_job.insert().values(
            id="job-consistency-dt", account_id=novel.account_id, job_key="consistency:dt",
            kind="consistency", title="一致性核对", project_id=novel.project, status="completed",
            result=json.dumps({"verdict": "drifted", "issues": [{
                "severity": "major", "category": "plot", "title": "期限对不上",
                "evidence": [{"chapter_id": 1, "chapter_number": 1, "quote": "正文"}],
                "explanation": "前后矛盾"}], "summary": "有偏移"}, ensure_ascii=False),
            event_sequence=1))

    saved = novel.client.post(f"/api/v1/writing/projects/{novel.project}/health/snapshots",
                              headers=novel.headers)
    assert saved.status_code == 201, saved.text
    body = saved.json()
    snapshot_id = body["snapshot_id"]
    assert body["report"]["stats"]["consistency_checked_at"]

    exported = novel.client.get(f"/api/v1/writing/projects/{novel.project}/health/export",
                                params={"format": "json", "snapshot_id": snapshot_id},
                                headers=novel.headers)
    assert exported.status_code == 200, exported.text
    payload = json.loads(exported.content.decode("utf-8"))
    assert payload["stats"]["consistency_checked_at"]
    assert any(row["kind"] == "consistency" for row in payload["findings"])