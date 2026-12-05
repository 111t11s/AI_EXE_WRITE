"""开篇与钩子形态：规划字段落库、契约暴露、体检提示。"""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from agents import writing_agents as agents
from api import generation_jobs
from api import novel_writing_api as writing
from api.chapter_shape import hook_label, opening_label, shape_prompt
from api.database import get_database
from api.novel_health import build_health_report
from api.novel_tables import tables
from api.writing_schemas import ChapterPlan, ChapterPlanDraft
from main import app

from test_writing_workflow import create_test_db

PROJECT = dict(title="形态测试", genre="都市", setting="现代都市", tone="轻松", target_length="长篇",
               protagonist_goal="查清旧案")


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
        chapter = create("chapters", project_id=project, volume_id=volume, chapter_number=1,
                         title="第 1 章", summary="计划摘要", opening_type="dialogue",
                         hook_type="twist", hook_strength=4)
        yield SimpleNamespace(engine=engine, client=client, headers=headers, project=project,
                              volume=volume, chapter=chapter)


def test_labels_and_prompt():
    assert opening_label("dialogue") == "对话引子"
    assert hook_label("twist") == "身份反转"
    assert opening_label("nope") == ""
    prompt = shape_prompt()
    assert "opening_type" in prompt and "hook_strength" in prompt and "blank（留白钩子）" in prompt


def test_plan_defaults_and_storage(novel):
    plan = ChapterPlan(title="第 2 章", summary="内容：主角查看旧票。")
    assert (plan.opening_type, plan.hook_type, plan.hook_strength) == ("scene", "unfinished", 3)
    with novel.engine.begin() as connection:
        row = connection.execute(select(tables["novel_chapter"]).where(
            tables["novel_chapter"].c.id == novel.chapter)).mappings().one()
    assert (row["opening_type"], row["hook_type"], row["hook_strength"]) == ("dialogue", "twist", 4)


def test_contract_exposes_shape(novel):
    contract = novel.client.get(f"/api/v1/writing/chapters/{novel.chapter}/contract",
                                headers=novel.headers)
    assert contract.status_code == 200, contract.text
    body = contract.json()
    assert body["opening"] == {"type": "dialogue", "label": "对话引子"}
    assert body["hook"] == {"type": "twist", "label": "身份反转", "strength": 4}


def test_plan_role_gets_shape_rule():
    request = agents.PLAN_CHAPTER.task
    assert "opening_type" in request and "hook_type" in request
    assert "opening_type" in agents.PLAN.task


def test_health_flags_missing_shape(novel):
    good = {"chapter_number": 1, "title": "第 1 章", "content": "正文" * 400, "word_count": 800,
            "actual_summary": "有摘要", "status": "draft",
            "opening_type": "dialogue", "hook_type": "twist", "hook_strength": 4}
    bad = dict(good, chapter_number=2, opening_type="", hook_type="", hook_strength=0)
    report = build_health_report([good, bad], [])
    shape = [row for row in report["findings"] if row["kind"] == "shape"]
    assert [row["chapter"] for row in shape] == [2, 2]
    assert {row["level"] for row in shape} == {"note"}
    assert "shape" in {row["key"] for row in report["checks"]}
