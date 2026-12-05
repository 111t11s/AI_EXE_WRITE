"""角色策略：主角配置、配角上限、别名、人物声音、首次出场回填。"""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from api import generation_jobs
from api import novel_writing_api as writing
from api.character_progress import replace_progress
from api.database import get_database
from api.novel_health import build_health_report, voice_flags
from api.novel_tables import tables
from api.writing_schemas import CharacterChapterUpdate, CharacterDraft, CharacterDraftList
from db import character_aliases as alias_db
from main import app

from test_writing_workflow import create_test_db

PROJECT = dict(title="角色策略测试", genre="都市", setting="现代都市", tone="轻松", target_length="长篇",
               protagonist_goal="查清旧案")
BODY = "陈默把旧票摊在灯下。「日期看不清了。」陈哥说。" * 20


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
        character = create("characters", project_id=project, name="陈默", role="主角 · 调查者",
                           summary="旧案调查者", personality="克制", background="旧港长大", goal="查清旧案",
                           motivation="执念", weakness="不信人", character_arc="从孤身到结盟",
                           abilities="查档", gender="男", age="二十岁", speech_style="话少，常说「先看证据」",
                           arc_stage="起：被动卷入")
        yield SimpleNamespace(engine=engine, client=client, headers=headers, project=project, character=character)


def character(**overrides):
    row = dict(category="supporting", name="配角甲", role="线人", summary="线人", personality="谨慎",
               background="码头", goal="混口饭", motivation="生存", weakness="贪财",
               character_arc="从摇摆到站队", abilities="打听消息")
    row.update(overrides)
    return CharacterDraft(**row)


def test_core_modes_are_validated():
    dual = CharacterDraftList(characters=[character(name="男主", category="protagonist", gender="男"),
                                          character(name="女主", category="protagonist", gender="女")])
    writing.validate_character_counts(dual, core=True, mode="dual")

    with pytest.raises(HTTPException) as error:
        writing.validate_character_counts(CharacterDraftList(characters=[
            character(name="男主", category="protagonist", gender="男")]), core=True, mode="single_female")
    assert "性别要求未满足" in error.value.detail

    ensemble = CharacterDraftList(characters=[character(name=f"主角{index}", category="protagonist",
                                                        gender="女" if index % 2 else "男")
                                              for index in range(1, 4)])
    writing.validate_character_counts(ensemble, core=True, mode="ensemble")

    with pytest.raises(HTTPException):
        writing.validate_character_counts(CharacterDraftList(characters=[
            character(name="独苗", category="protagonist", gender="男")]), core=True, mode="ensemble")


def test_supporting_cap_and_explicit_count():
    nine = CharacterDraftList(characters=[character(name=f"配角{index}") for index in range(9)])
    with pytest.raises(HTTPException) as error:
        writing.validate_character_counts(nine, core=False, count=None)
    assert "最多生成 8 位" in error.value.detail
    writing.validate_character_counts(CharacterDraftList(characters=nine.characters[:2]),
                                      core=False, count=2)


def test_aliases_are_stored_and_resolved(novel):
    assert alias_db.save_aliases(novel.engine, novel.project, novel.character, ["陈哥", "小陈"]) == 2
    assert alias_db.save_aliases(novel.engine, novel.project, novel.character, ["陈哥"]) == 0
    mapping = alias_db.aliases_by_character(novel.engine, novel.project)
    assert sorted(mapping[novel.character]) == ["小陈", "陈哥"]
    assert alias_db.resolve_names(novel.engine, novel.project)["陈哥"] == novel.character


def test_progress_accepts_alias_and_backfills_first_chapter(novel):
    alias_db.save_aliases(novel.engine, novel.project, novel.character, ["陈哥"])
    with novel.engine.begin() as connection:
        outline_id = connection.execute(tables["novel_outline"].insert().values(
            project_id=novel.project, version_no=1, summary="一版", central_conflict="冲突",
            themes="信任")).lastrowid
        volume = connection.execute(tables["novel_outline_volume"].insert().values(
            outline_id=outline_id, volume_number=1, title="第一卷", summary="卷摘要",
            protagonist_goal="查清旧案", main_conflict="对手拦截", climax="公开证据",
            ending_hook="新的追兵")).lastrowid
        chapter_id = connection.execute(tables["novel_chapter"].insert().values(
            project_id=novel.project, volume_id=volume, chapter_number=1, title="第 1 章",
            summary="计划", content="「陈哥，船票呢？」", status="draft", word_count=10,
        )).lastrowid
        chapter = {"id": chapter_id, "project_id": novel.project, "volume_id": volume,
                   "chapter_number": 1, "content": "「陈哥，船票呢？」"}
        update = CharacterChapterUpdate(character_id=novel.character, actions="被点名",
                                        current_state="在码头", relationships="与主角相识",
                                        evidence=["「陈哥，船票呢？」"])
        problems = replace_progress(connection, chapter, chapter["content"], [update], strict=False)
        assert problems == []
    with novel.engine.begin() as connection:
        row = connection.execute(select(tables["novel_character"].c.first_appearance_chapter).where(
            tables["novel_character"].c.id == novel.character)).scalar()
    assert row == 1


def test_health_counts_alias_presence_and_voice():
    chapters = [{"chapter_number": number, "title": f"第 {number} 章", "content": BODY,
                 "word_count": 800, "actual_summary": "摘要", "status": "draft",
                 "opening_type": "scene", "hook_type": "twist"} for number in (1, 2)]
    characters = [{"id": 1, "name": "陈默", "role": "主角", "speech_style": "话少，常说「先看证据」",
                   "aliases": ["陈哥"]}]
    report = build_health_report(chapters, characters)
    presence = [row for row in report["findings"] if row["kind"] == "presence"]
    assert presence == []                       # 只写「陈哥」也算出场，不报断档
    voice = [row for row in report["findings"] if row["kind"] == "voice"]
    assert voice and "未见落实" in voice[0]["title"]
    assert voice_flags(chapters, characters)[0]["level"] == "note"


def test_relationship_status_can_be_ended(novel):
    second = novel.client.post("/api/v1/characters", json={
        "project_id": novel.project, "name": "沈砚", "role": "配角 · 搭档", "summary": "搭档",
    }, headers=novel.headers).json()["id"]
    created = novel.client.post("/api/v1/character-relationships", json={
        "source_character_id": novel.character, "target_character_id": second,
        "relationship_type": "搭档", "description": "一起查旧案"}, headers=novel.headers)
    assert created.status_code == 201, created.text
    relationship_id = created.json()["id"]
    updated = novel.client.patch(f"/api/v1/character-relationships/{relationship_id}",
                                 json={"status": "ended"}, headers=novel.headers)
    assert updated.status_code == 200 and updated.json()["status"] == "ended"
