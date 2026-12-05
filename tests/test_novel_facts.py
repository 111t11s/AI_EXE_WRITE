"""设定与事实词典：登记、去重、注入与自报数字核对。"""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api import generation_jobs
from api import novel_writing_api as writing
from api import novel_writing_store as store
from api.database import get_database
from api.novel_health import build_health_report, count_chars, parse_number, self_reported_number_issues
from api.novel_tables import tables
from api.writing_schemas import ChapterContentDraft, ChapterSummaryDraft, DraftRequest
from db import facts as facts_db
from db.facts import fact
from main import app

from test_writing_workflow import create_test_db

PROJECT = dict(title="事实词典测试", genre="都市", setting="现代都市", tone="轻松", target_length="长篇",
               protagonist_goal="查清旧案")
PLAN_SUMMARY = "计划摘要：主角发现旧票"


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
                         title="第 1 章", summary=PLAN_SUMMARY)
        account_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
        yield SimpleNamespace(engine=engine, client=client, headers=headers, project=project,
                              volume=volume, chapter=chapter, account_id=account_id)


class DummySession:
    async def __aenter__(self):
        return None

    async def __aexit__(self, *args):
        return False


def patch_summary(monkeypatch, novel, artifact):
    async def loader(_loader, _chapter_id, *_rest):
        return {"project": {"id": novel.project}, "world": {"id": 1}, "characters": [],
                "previous_chapter": None,
                "chapter": {"id": novel.chapter, "project_id": novel.project, "volume_id": novel.volume,
                            "chapter_number": 1, "title": "第 1 章", "summary": PLAN_SUMMARY,
                            "content": "", "status": "planned"}}

    async def attach(_engine, _chapter_id, context):
        return context

    async def summary_context(_session, _chapter_id):
        return {"project": {"id": novel.project}, "chapter": {"chapter_number": 1}, "content": "正文"}

    async def fake_generate(role, context, payload):
        if role is writing.agents.CHAPTER_SUMMARY:
            return artifact
        return ChapterContentDraft(content="他把旧票摊在灯下。" * 40)

    monkeypatch.setattr(writing, "load_context", loader)
    monkeypatch.setattr(writing, "attach_chapter_characters", attach)
    monkeypatch.setattr(writing, "chapter_summary_context", summary_context)
    monkeypatch.setattr(writing, "novel_session", lambda: DummySession())
    monkeypatch.setattr(writing, "generate", fake_generate)


def test_facts_are_saved_once_and_deduplicated(novel):
    items = [SimpleNamespace(name="主角年龄", category="number", value="二十岁"),
             SimpleNamespace(name="旧票日期", category="item", value="被水浸模糊")]
    assert facts_db.save_facts(novel.engine, novel.project, 1, items) == 2
    # 同名事实不覆盖
    assert facts_db.save_facts(novel.engine, novel.project, 3,
                               [SimpleNamespace(name="主角年龄", category="number", value="三十岁")]) == 0
    with novel.engine.begin() as connection:
        rows = connection.execute(select(fact.c.name, fact.c.value, fact.c.first_chapter)
                                  .where(fact.c.project_id == novel.project)).all()
    assert {row[0] for row in rows} == {"主角年龄", "旧票日期"}
    assert dict((row[0], row[1]) for row in rows)["主角年龄"] == "二十岁"
    assert facts_db.list_active(novel.engine, novel.project)[0]["name"] in {"主角年龄", "旧票日期"}


def test_summary_registers_facts(novel, monkeypatch):
    patch_summary(monkeypatch, novel, ChapterSummaryDraft(
        summary="主角拿到旧票，但票面日期被水浸得看不清，只能先收进内袋。" * 4,
        facts=[{"name": "旧票日期", "category": "item", "value": "被水浸模糊"}]))
    user = SimpleNamespace(id=novel.account_id)
    import asyncio
    asyncio.run(writing.write_draft(novel.chapter, DraftRequest(target_characters=2000), user, novel.engine))
    with novel.engine.begin() as connection:
        rows = connection.execute(select(fact.c.name, fact.c.first_chapter)).all()
    assert rows == [("旧票日期", 1)]


def test_facts_are_injected_into_context(novel, monkeypatch):
    facts_db.save_facts(novel.engine, novel.project, 1,
                        [SimpleNamespace(name="主角年龄", category="number", value="二十岁")])
    context = {"project": {"id": novel.project}}
    import asyncio
    result = asyncio.run(writing.attach_project_facts(novel.engine, context))
    assert result["facts"][0]["name"] == "主角年龄"


def test_fact_crud_routes(novel):
    created = novel.client.post("/api/v1/facts", json={
        "project_id": novel.project, "name": "密旨字数", "category": "number", "value": "八个字"},
        headers=novel.headers)
    assert created.status_code == 201, created.text
    listed = novel.client.get("/api/v1/facts", params={"project_id": novel.project},
                              headers=novel.headers)
    assert listed.status_code == 200
    assert any(row["name"] == "密旨字数" for row in listed.json()["items"])


def test_parse_and_self_reported_numbers():
    assert parse_number("八") == 8 and parse_number("十二") == 12 and parse_number("20") == 20
    assert parse_number("一百零八") == 108
    assert count_chars("明天见") == 3
    assert self_reported_number_issues(1, "他写下「明天见」三个字。") == []
    issue = self_reported_number_issues(1, "他写下「明天见」四个字。")
    assert issue and issue[0]["kind"] == "numbers" and issue[0]["level"] == "fix"
    assert self_reported_number_issues(2, "八个字的「密旨内容在这里」")[0]["kind"] == "numbers"


def test_health_report_includes_number_check():
    chapters = [{"chapter_number": 1, "title": "第 1 章", "content": "他说「明天见」四个字。" * 60,
                 "word_count": 1200, "actual_summary": "有摘要", "status": "draft"}]
    report = build_health_report(chapters, [])
    assert "numbers" in {row["kind"] for row in report["findings"]}
    assert {row["key"] for row in report["checks"]} >= {"numbers"}
