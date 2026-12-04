"""章节规划逐章生成：按本卷字数预规划章数、逐章校验保存、单章失败不影响整卷。"""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from api import generation_jobs
from api import novel_writing_api as writing
from api.database import get_database
from api.novel_tables import tables
from api.writing_schemas import ChapterPlan, ChapterPlanDraft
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
    return SimpleNamespace(engine=engine, client=client, headers=headers, project=project,
                           outline=outline, volume=volume)


def fake_context(novel, plan_range):
    return {
        "project": {"id": novel.project, "title": "测试小说", "genre": "都市"},
        "outline": {"id": novel.outline, "version_no": 1, "summary": "一版", "central_conflict": "冲突",
                    "themes": ""},
        "world": {"id": 1, "summary": "", "rules": ""},
        "volume": {"id": novel.volume, "volume_number": 1, "title": "第一卷", "summary": "卷摘要",
                   "target_word_min": 6000, "target_word_max": 7000, "outline_id": novel.outline},
        "volumes": [], "plot_beats": [], "volume_characters": [], "characters": [],
        "chapter_plan_range": plan_range, "previous_chapter": None,
        "chapter_plan": None, "previous_chapters": [],
    }


def patch_context(monkeypatch, novel, plan_range):
    async def loader(*_args, **_kwargs):
        return fake_context(novel, plan_range)
    monkeypatch.setattr(writing, "load_context", loader)


def chapter(**overrides):
    row = dict(title="落水得卷", summary="内容：主角在后宅落水，被人救起，发现手中多了一本书。")
    row.update(overrides)
    return ChapterPlan(**row)


def chapter_rows(novel):
    with novel.engine.begin() as connection:
        return connection.execute(select(tables["novel_chapter"].c.chapter_number).where(
            tables["novel_chapter"].c.volume_id == novel.volume).order_by(
            tables["novel_chapter"].c.chapter_number)).scalars().all()


def plan(novel, monkeypatch):
    return novel.client.post(f"/api/v1/writing/volumes/{novel.volume}/chapter-plan",
                             json={"start_chapter": 1}, headers=novel.headers)


def test_chapters_are_planned_one_by_one_and_saved(novel, monkeypatch):
    patch_context(monkeypatch, novel, {"min": 2, "max": 3, "target": 2})
    calls = []

    async def fake_generate(role, context, payload):
        calls.append((role, context["chapter_plan"]["index"]))
        return chapter(title=f"第 {context['chapter_plan']['index']} 章标题")

    monkeypatch.setattr(writing, "generate", fake_generate)
    response = plan(novel, monkeypatch)
    assert response.status_code == 201, response.text
    body = response.json()
    assert [row["chapter_number"] for row in body["chapters"]] == [1, 2]
    assert body["failed_count"] == 0 and body["warnings"] == []
    assert len(calls) == 2 and all(role is writing.agents.PLAN_CHAPTER for role, _ in calls)
    assert chapter_rows(novel) == [1, 2]


def test_one_bad_chapter_does_not_fail_the_volume(novel, monkeypatch):
    patch_context(monkeypatch, novel, {"min": 2, "max": 3, "target": 2})
    attempts = []

    async def fake_generate(role, context, payload):
        index = context["chapter_plan"]["index"]
        attempts.append(index)
        if index == 1:
            raise HTTPException(502, "模型返回的章节规划缺少摘要")
        return chapter(title=f"第 {index} 章标题")

    monkeypatch.setattr(writing, "generate", fake_generate)
    response = plan(novel, monkeypatch)
    assert response.status_code == 201, response.text
    body = response.json()
    assert [row["chapter_number"] for row in body["chapters"]] == [2]
    assert body["failed_count"] == 1
    assert "第 1 章" in body["warnings"][0]
    assert attempts.count(1) == writing.PLAN_ATTEMPTS   # 失败章节会按次数重试
    assert chapter_rows(novel) == [2]


def test_all_chapters_failing_raises(novel, monkeypatch):
    patch_context(monkeypatch, novel, {"min": 2, "max": 3, "target": 2})

    async def fake_generate(role, context, payload):
        raise HTTPException(502, "模型返回空内容")

    monkeypatch.setattr(writing, "generate", fake_generate)
    response = plan(novel, monkeypatch)
    assert response.status_code == 502
    assert "均未通过校验" in response.json()["detail"]
    assert chapter_rows(novel) == []


def test_volume_without_word_budget_keeps_single_call(novel, monkeypatch):
    patch_context(monkeypatch, novel, {"min": 1, "max": 80, "target": None})
    calls = []

    async def fake_generate(role, context, payload):
        calls.append(role)
        return ChapterPlanDraft(chapters=[chapter(title="整卷一次")])

    monkeypatch.setattr(writing, "generate", fake_generate)
    response = plan(novel, monkeypatch)
    assert response.status_code == 201, response.text
    assert calls == [writing.agents.PLAN]
    assert len(response.json()["chapters"]) == 1


def test_bulk_save_still_behaves_the_same(novel):
    """逐章改造后，整卷保存函数的行为不变（旧路径仍在使用）。"""
    from api.novel_writing_store import save_chapter_plan

    artifact = ChapterPlanDraft(chapters=[chapter(title="第一章"), chapter(title="第二章")])
    receipt = save_chapter_plan(novel.engine, novel.project, novel.volume, 1, artifact)
    assert [row.chapter_number for row in receipt.chapters] == [1, 2]
    assert receipt.foreshadow_count == 0 and receipt.failed_count == 0
    assert chapter_rows(novel) == [1, 2]



def seed_chapter(novel, number, title="已有章节"):
    response = novel.client.post("/api/v1/chapters", json={
        "project_id": novel.project, "volume_id": novel.volume, "chapter_number": number,
        "title": title, "summary": "已有规划"}, headers=novel.headers)
    assert response.status_code == 201, response.text


def test_fill_gaps_only_plans_missing_numbers(novel, monkeypatch):
    patch_context(monkeypatch, novel, {"min": 2, "max": 3, "target": 2})
    seed_chapter(novel, 1, "第一章")
    seed_chapter(novel, 3, "第三章")
    calls = []

    async def fake_generate(role, context, payload):
        calls.append((context["chapter_plan"]["index"], context["chapter_plan"]["chapter_number"]))
        return chapter(title="补第二章")

    monkeypatch.setattr(writing, "generate", fake_generate)
    response = novel.client.post(f"/api/v1/writing/volumes/{novel.volume}/chapter-plan",
                                 json={"fill_gaps": True}, headers=novel.headers)
    assert response.status_code == 201, response.text
    body = response.json()
    assert [row["chapter_number"] for row in body["chapters"]] == [2]
    assert calls == [(2, 2)]          # 本卷第 2 章，全书第 2 章
    assert chapter_rows(novel) == [1, 2, 3]


def test_fill_gaps_without_holes_returns_a_warning(novel, monkeypatch):
    patch_context(monkeypatch, novel, {"min": 2, "max": 3, "target": 2})
    seed_chapter(novel, 1)
    seed_chapter(novel, 2)
    calls = []

    async def fake_generate(role, context, payload):
        calls.append(role)
        return chapter()

    monkeypatch.setattr(writing, "generate", fake_generate)
    response = novel.client.post(f"/api/v1/writing/volumes/{novel.volume}/chapter-plan",
                                 json={"fill_gaps": True}, headers=novel.headers)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["chapters"] == [] and calls == []
    assert "没有缺号" in body["warnings"][0]


def test_tail_gap_is_recorded_and_can_be_filled(novel, monkeypatch):
    patch_context(monkeypatch, novel, {"min": 2, "max": 3, "target": 2})
    failing = {"on": True}

    async def fake_generate(role, context, payload):
        index = context["chapter_plan"]["index"]
        if index == 2 and failing["on"]:
            raise HTTPException(502, "模型返回空内容")
        return chapter(title=f"第 {index} 章")

    monkeypatch.setattr(writing, "generate", fake_generate)
    first = plan(novel, monkeypatch)
    assert first.status_code == 201, first.text
    assert [row["chapter_number"] for row in first.json()["chapters"]] == [1]
    # 末尾失败的第 2 章仍然记进计划区间，后面才能补回来
    with novel.engine.begin() as connection:
        row = connection.execute(select(tables["novel_outline_volume"].c.planned_chapter_start,
                                        tables["novel_outline_volume"].c.planned_chapter_end)
                                 .where(tables["novel_outline_volume"].c.id == novel.volume)).one()
    assert tuple(row) == (1, 2)

    failing["on"] = False
    second = novel.client.post(f"/api/v1/writing/volumes/{novel.volume}/chapter-plan",
                               json={"fill_gaps": True}, headers=novel.headers)
    assert second.status_code == 201, second.text
    assert [row["chapter_number"] for row in second.json()["chapters"]] == [2]
    assert chapter_rows(novel) == [1, 2]
