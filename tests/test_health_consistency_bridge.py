"""体检与一致性核对互相注入：体检先跑、结论作为已知项；核对结果回流体检。"""

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api import generation_jobs
from api.consistency_scope import build_consistency_scope
from api.database import get_database
from api.novel_health import build_health_report, consistency_findings
from api.novel_tables import tables
from db import generation_jobs as job_db
from db.generation_jobs import generation_job
from main import app

from test_writing_workflow import create_test_db

PROJECT = dict(title="桥接测试", genre="都市", setting="现代都市", tone="轻松", target_length="长篇",
               protagonist_goal="查清旧案")
BODY = "他把旧票摊在灯下。「日期看不清了。」她说。" * 20
ISSUES = [{
    "severity": "major", "category": "character", "title": "主角已知信息越界",
    "evidence": [{"chapter_id": 1, "chapter_number": 1, "quote": "「日期看不清了。」"}],
    "basis": {"kind": "character", "record_id": 1, "label": "陈默"},
    "explanation": "本章让主角说出他尚未得知的旧案细节。",
    "suggestion": "改成从他人转述中得知。",
}, {
    "severity": "minor", "category": "continuity", "title": "时间线跳跃",
    "evidence": [{"chapter_id": 2, "chapter_number": 2, "quote": "三天后"}],
    "basis": {"kind": "outline", "record_id": 1, "label": "大纲"},
    "explanation": "与前章时间衔接不明确。", "suggestion": "补一句过渡。",
}]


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
               summary="计划", content=BODY, status="draft", word_count=len(BODY), actual_summary="摘要")
        account_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
        yield SimpleNamespace(engine=engine, client=client, headers=headers, project=project,
                              outline=outline, volume=volume, account_id=account_id)


def insert_consistency_job(novel, issues):
    with novel.engine.begin() as connection:
        connection.execute(generation_job.insert().values(
            id="job-consistency-1", account_id=novel.account_id, job_key="consistency:1",
            kind="consistency", title="一致性核对", project_id=novel.project, status="completed",
            result=json.dumps({"verdict": "drifted", "issues": issues, "summary": "有偏移"},
                               ensure_ascii=False), event_sequence=1))

        # tables[] 没有主键信息，用显式 id 插入后无需 lastrowid


def test_consistency_issues_are_mapped_into_report():
    findings = consistency_findings({"checked_at": "2026-12-05T10:00:00", "issues": ISSUES})
    assert [row["level"] for row in findings] == ["fix", "advise"]
    assert findings[0]["chapter"] == 1 and findings[1]["chapter"] == 2
    assert findings[0]["detail"].startswith("[character]")

    report = build_health_report(
        [{"chapter_number": 1, "title": "第 1 章", "content": BODY, "word_count": 800,
          "actual_summary": "摘要", "status": "draft", "opening_type": "scene", "hook_type": "twist"}],
        [], None, {"checked_at": "2026-12-05T10:00:00", "issues": ISSUES})
    assert {"consistency"} <= {row["kind"] for row in report["findings"]}
    assert report["stats"]["consistency_checked_at"] == "2026-12-05T10:00:00"
    assert "consistency" in {row["key"] for row in report["checks"]}


def test_health_endpoint_merges_latest_consistency(novel):
    insert_consistency_job(novel, ISSUES)
    response = novel.client.get(f"/api/v1/writing/projects/{novel.project}/health", headers=novel.headers)
    assert response.status_code == 200, response.text
    report = response.json()
    consistency = [row for row in report["findings"] if row["kind"] == "consistency"]
    assert len(consistency) == 2
    assert report["stats"]["consistency_checked_at"]
    checks = {row["key"]: row for row in report["checks"]}
    assert checks["consistency"]["level"] == "fix"


def test_latest_result_prefers_newest(novel):
    insert_consistency_job(novel, ISSUES[:1])
    latest = job_db.latest_result(novel.engine, novel.project, "consistency")
    assert latest and latest["result"]["issues"][0]["title"] == "主角已知信息越界"
    assert job_db.latest_result(novel.engine, novel.project, "plan") is None


def test_health_issues_are_injected_into_consistency_scope():
    context = {"project": {"id": 1}, "characters": [], "volumes": [], "selected_chapters": [],
               "known_health_issues": [{"chapter": 1, "kind": "quote", "detail": "引号不配对"}],
               "scope_notes": []}
    scope = build_consistency_scope(context, [], include_content=False)
    assert scope["known_health_issues"][0]["kind"] == "quote"
    assert any("known_health_issues" in note for note in scope["scope_notes"])
