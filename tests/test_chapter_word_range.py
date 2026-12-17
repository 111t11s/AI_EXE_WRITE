"""正文生成后的字数校验：按分卷预算折算每章区间，超出时按章节规划修复。"""

import asyncio

import pytest
from fastapi.testclient import TestClient

from api import generation_jobs
from api import novel_writing_api as writing
from api.database import get_database
from api.writing_schemas import DraftRequest
from main import app
from test_writing_workflow import create_test_db
from types import SimpleNamespace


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
    return SimpleNamespace(engine=engine, create=create, project=project, outline=outline)


def volume_with_chapters(novel, count, word_min, word_max):
    volume = novel.create("outline-volumes", outline_id=novel.outline, volume_number=1, title="第一卷",
                          summary="卷摘要", target_word_min=word_min, target_word_max=word_max)
    for number in range(1, count + 1):
        novel.create("chapters", project_id=novel.project, volume_id=volume, chapter_number=number,
                     title=f"第{number}章", content="字" * 120)
    return volume


def test_range_is_derived_from_the_volume_budget(novel):
    volume = volume_with_chapters(novel, 8, 20000, 30000)
    assert writing.chapter_word_range(novel.engine, {"volume_id": volume}) == {
        "min": 2500, "max": 3750, "chapter_count": 8}


def test_upper_bound_only_leaves_the_lower_side_open(novel):
    volume = volume_with_chapters(novel, 6, 0, 30000)
    assert writing.chapter_word_range(novel.engine, {"volume_id": volume}) == {
        "min": 100, "max": 5000, "chapter_count": 6}


def test_unplanned_volume_skips_the_check(novel):
    volume = volume_with_chapters(novel, 3, 0, 0)
    assert writing.chapter_word_range(novel.engine, {"volume_id": volume}) is None
    assert writing.chapter_word_range(novel.engine, {"volume_id": None}) is None


def test_draft_without_volume_budget_uses_target_characters(novel):
    volume = volume_with_chapters(novel, 2, 0, 0)
    assert writing.draft_word_range(novel.engine, {"volume_id": volume}, 2000) == {
        "min": 1800, "max": 2200}
    assert writing.draft_word_range(novel.engine, {"volume_id": volume}, 300) == {
        "min": 270, "max": 330}


def test_draft_volume_budget_takes_priority_over_target_characters(novel):
    volume = volume_with_chapters(novel, 8, 20000, 30000)
    assert writing.draft_word_range(novel.engine, {"volume_id": volume}, 1000) == {
        "min": 2500, "max": 3750, "chapter_count": 8}


def test_health_uses_stored_target_range_when_volume_has_no_budget(novel):
    volume = volume_with_chapters(novel, 2, 0, 0)
    chapters = [{"volume_id": volume, "check_state": {"word_range": {"min": 1800, "max": 2200}}}]
    writing.attach_health_word_ranges(novel.engine, chapters)
    assert chapters[0]["word_range"] == {"min": 1800, "max": 2200}


def test_content_inside_the_range_is_kept():
    calls = []

    async def fake_generate(role, context, payload):
        calls.append(role)
        return SimpleNamespace(content="字" * 3000)

    original = writing.generate
    writing.generate = fake_generate
    try:
        content, notes = asyncio.run(writing.fit_chapter_length(
            {}, "字" * 2600, {"min": 2500, "max": 3500}, DraftRequest()))
    finally:
        writing.generate = original
    assert content == "字" * 2600 and notes == [] and calls == []


def test_short_draft_is_expanded_once_and_kept():
    calls = []

    async def fake_generate(role, context, payload):
        calls.append((role, context["draft"]["chars"], context["word_range"]))
        return SimpleNamespace(content="字" * 3100)

    original = writing.generate
    writing.generate = fake_generate
    try:
        content, notes = asyncio.run(writing.fit_chapter_length(
            {"chapter": {"chapter_number": 1}}, "字" * 900, {"min": 2500, "max": 3500}, DraftRequest()))
    finally:
        writing.generate = original
    assert content == "字" * 3100
    assert calls == [(writing.agents.DRAFT_LENGTH_FIX, 900, {"min": 2500, "max": 3500})]
    assert notes and "扩写" in notes[0]


def test_repair_failure_keeps_the_previous_draft():
    async def fake_generate(role, context, payload):
        raise writing.HTTPException(502, "模型返回空内容")

    original = writing.generate
    writing.generate = fake_generate
    try:
        content, notes = asyncio.run(writing.fit_chapter_length(
            {}, "字" * 900, {"min": 2500, "max": 3500}, DraftRequest()))
    finally:
        writing.generate = original
    assert content == "字" * 900
    assert notes and "失败" in notes[0]


def test_still_out_of_range_is_reported():
    async def fake_generate(role, context, payload):
        return SimpleNamespace(content="字" * 1200)

    original = writing.generate
    writing.generate = fake_generate
    try:
        content, notes = asyncio.run(writing.fit_chapter_length(
            {}, "字" * 900, {"min": 2500, "max": 3500}, DraftRequest()))
    finally:
        writing.generate = original
    assert len(content) == 1200
    assert any("仍不在" in note for note in notes)
