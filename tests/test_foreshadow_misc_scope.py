import asyncio

from sqlalchemy import update

from api import novel_writing_api as writing
from api.writing_schemas import ChapterSelfCheck, MiscNoteCandidate, VolumeMiscMerge
from db import foreshadows as foreshadow_db
from db import misc_notes as misc_db
from test_character_generation import novel  # noqa: F401 - pytest fixture


def test_foreshadow_level_filter_and_short_purge(novel):
    project, engine = novel["project"], novel["engine"]
    early = novel["create"](
        "chapters", project_id=project, volume_id=novel["volume"], chapter_number=10,
        title="早期", summary="预埋", status="draft", content="早期正文。")
    late = novel["create"](
        "chapters", project_id=project, volume_id=novel["volume"], chapter_number=31,
        title="晚期", summary="已过二十章", status="draft", content="晚期正文。")
    short = foreshadow_db.create(engine, project, {
        "title": "短期线索", "category": "event", "level": "short", "status": "planted"})
    book = foreshadow_db.create(engine, project, {
        "title": "全书线索", "category": "prophecy", "level": "book", "status": "planted"})
    table = foreshadow_db.foreshadow
    with engine.begin() as connection:
        connection.execute(update(table).where(table.c.id.in_([short, book])).values(
            planted_volume_id=novel["volume"], planted_chapter_id=early))

    assert foreshadow_db.purge_expired_short(engine, project, 30) == 0
    assert foreshadow_db.purge_expired_short(engine, project, 31) == 1
    assert foreshadow_db.get(engine, project, short) is None
    assert foreshadow_db.get(engine, project, book) is not None

    listed = novel["client"].get(
        f"/api/v1/writing/projects/{project}/foreshadows",
        params={"level": "book"}, headers=novel["headers"]["writer"])
    assert listed.status_code == 200
    assert {item["title"] for item in listed.json()["items"]} == {"全书线索"}
    assert listed.json()["items"][0]["level_label"] == "全书级伏笔"


def test_manual_foreshadow_volume_level_requires_target_volume(novel):
    project = novel["project"]
    response = novel["client"].post(
        f"/api/v1/writing/projects/{project}/foreshadows",
        headers=novel["headers"]["writer"],
        json={"title": "卷级线索", "level": "volume", "category": "event"})
    assert response.status_code == 422
    ok = novel["client"].post(
        f"/api/v1/writing/projects/{project}/foreshadows",
        headers=novel["headers"]["writer"],
        json={"title": "卷级线索", "level": "volume", "category": "event",
              "target_volume_id": novel["volume"], "summary": "本卷回收"})
    assert ok.status_code == 201, ok.text
    assert ok.json()["level"] == "volume" and ok.json()["target_volume_id"] == novel["volume"]


def test_misc_volume_scope_chapter_write_and_manual_edit(novel):
    project, engine = novel["project"], novel["engine"]
    chapter = novel["create"](
        "chapters", project_id=project, volume_id=novel["volume"], chapter_number=5,
        title="旧地图", summary="旧地图出现", status="draft", content="旧地图展开。")
    saved = misc_db.save_analysis_candidates(engine, project, {
        "id": chapter, "volume_id": novel["volume"]}, [{
            "note_type": "location", "title": "旧地图", "summary": "第一卷里出现的地图"}])
    assert saved == 1
    page = misc_db.list_page(engine, project, 1, 8, "all", "volume", novel["volume"])
    assert page["total"] == 1
    item = page["items"][0]
    assert item["scope"] == "volume" and item["volume_id"] == novel["volume"]

    updated = novel["client"].patch(
        f"/api/v1/writing/projects/{project}/misc-notes/{item['id']}",
        headers=novel["headers"]["writer"],
        json={"summary": "用户修正过的旧地图摘要", "details": "用户补充"})
    assert updated.status_code == 200, updated.text
    assert updated.json()["summary"] == "用户修正过的旧地图摘要"
    assert updated.json()["manual_override"] is True
    filtered = misc_db.list_page(engine, project, 1, 8, "all", "volume", novel["volume"])
    assert filtered["total"] == 1 and filtered["type_counts"]["location"] == 1

    global_note = misc_db.create(engine, project, {
        "note_type": "item", "scope": "global", "title": "旧船票",
        "summary": "全书通用", "source": "manual"})
    assert misc_db.get(engine, project, global_note)["scope"] == "global"


def test_volume_misc_merge_keeps_volume_records(novel):
    project, engine = novel["project"], novel["engine"]
    chapter = novel["create"](
        "chapters", project_id=project, volume_id=novel["volume"], chapter_number=6,
        title="归并", summary="本卷结束", status="draft", content="正文。")
    misc_db.save_analysis_candidates(engine, project, {
        "id": chapter, "volume_id": novel["volume"]}, [{
            "note_type": "item", "title": "旧船票", "summary": "第一卷线索"}])
    result = misc_db.save_volume_merge(engine, project, novel["volume"], [{
        "note_type": "item", "title": "旧船票", "summary": "跨卷仍然有效",
        "details": "来自第一卷"}])
    assert result["created"] == 1 and result["marked"] == 1
    volume_rows = misc_db.list_volume_notes(engine, project, novel["volume"])
    assert len(volume_rows) == 1
    assert volume_rows[0]["summary"] == "第一卷线索"
    assert volume_rows[0]["merged_at"] and volume_rows[0]["merged_global_id"]
    globals_ = misc_db.list_global_notes(engine, project)
    assert len(globals_) == 1 and globals_[0]["summary"] == "跨卷仍然有效"


def test_chapter_completion_auto_merges_global_misc(novel, monkeypatch):
    project, engine = novel["project"], novel["engine"]
    chapter = novel["create"](
        "chapters", project_id=project, volume_id=novel["volume"], chapter_number=7,
        title="卷末", summary="最后一章", status="draft", content="章节正文。")

    async def fake_generate(role, context, payload=None):
        if role is writing.agents.VOLUME_MISC_MERGE:
            return VolumeMiscMerge(notes=[{
                "note_type": "item", "title": "旧船票", "summary": "跨卷通用",
                "details": "本卷证实"}])
        return ChapterSelfCheck(summary="已完成", consistency_notes=[], misc_notes=[
            MiscNoteCandidate(note_type="item", title="旧船票", summary="本卷线索",
                              evidence=[{"chapter_id": chapter, "quote": "章节正文"}])])

    monkeypatch.setattr(writing, "generate", fake_generate)
    context = {
        "project": {"id": project}, "world": {}, "characters": [],
        "character_progress": [], "outline": {}, "volume": {"id": novel["volume"]},
        "chapter": {"id": chapter, "project_id": project, "volume_id": novel["volume"],
                    "chapter_number": 7, "title": "卷末", "summary": "最后一章"},
    }
    receipt = asyncio.run(writing.with_chapter_self_check(
        {"warning": ""}, chapter, "章节正文。", context, None, None, engine))
    assert "自动销毁" not in receipt["warning"]
    volume_rows = misc_db.list_volume_notes(engine, project, novel["volume"])
    assert len(volume_rows) == 1 and volume_rows[0]["scope"] == "volume"
    assert volume_rows[0]["merged_at"] is not None
    globals_ = misc_db.list_global_notes(engine, project)
    assert len(globals_) == 1 and globals_[0]["summary"] == "跨卷通用"
