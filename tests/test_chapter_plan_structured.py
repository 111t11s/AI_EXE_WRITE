import asyncio

from sqlalchemy import select

from api import novel_writing_api as writing
from api.chapter_contract import build_chapter_contract
from api.novel_tables import tables
from api.novel_writing_store import (
    load_chapter_plan, supplement_plan_cast_characters,
)
from api.writing_schemas import (
    ChapterContractDraft, ChapterPlan, ChapterPlanCast, ChapterPlanDraft, ChapterPlanScene,
    ChapterSceneBeat, ChapterSceneDialogue,
)
from db.chapter_characters import chapter_character
from test_character_generation import novel  # noqa: F401 - pytest fixture


def _theme():
    return "主角潜入旧城取得密信，遭宿敌阻拦，发现军师预言，被迫决定寻找旧盟"


def _plan(title="旧城密信", **overrides):
    values = {
        "title": title,
        "theme": _theme(),
        "scenes": [ChapterPlanScene(
            name="破庙", action="苏河拦住顾临舟",
            dialogue=[ChapterSceneDialogue(speaker="苏河", line="军师算到你有此一劫")])],
    }
    values.update(overrides)
    return ChapterPlan(**values)


def test_structured_plan_saves_theme_cast_scenes(novel):
    project = novel["project"]
    character = novel["create"](
        "characters", project_id=project, name="顾临舟", role="主角", summary="主角")
    plan = _plan(cast=[
        ChapterPlanCast(character_id=character, name="顾临舟", presence="present",
                        importance="protagonist", action="潜入旧城"),
        ChapterPlanCast(character_id=None, name="军师", presence="mentioned",
                        importance="important", mention_type="speech",
                        action="由苏河转述预言"),
    ])
    collection = ChapterPlanDraft(chapters=[plan])
    receipt = writing.save_chapter_plan(
        novel["engine"], project, novel["volume"], 1, collection)
    chapter_id = receipt.chapters[0].chapter_id
    chapter = tables["novel_chapter"]
    with novel["engine"].begin() as connection:
        row = connection.execute(select(chapter).where(chapter.c.id == chapter_id)).mappings().one()
    assert row["summary"] == _theme()
    saved = load_chapter_plan(novel["engine"], chapter_id)
    assert saved["theme"] == _theme()
    assert len(saved["cast"]) == 2 and saved["cast"][1]["presence"] == "mentioned"
    assert saved["scenes"][0]["dialogue"][0]["speaker"] == "苏河"

    result = supplement_plan_cast_characters(
        novel["engine"], project, chapter_id, 1)
    assert result["created"] == 1 and result["resolved"] >= 1
    saved = load_chapter_plan(novel["engine"], chapter_id)
    assert all(item.get("character_id") for item in saved["cast"])
    with novel["engine"].begin() as connection:
        names = {row[0] for row in connection.execute(
            select(tables["novel_character"].c.name).where(
                tables["novel_character"].c.project_id == project)).all()}
        cast_ids = {row[0] for row in connection.execute(
            select(chapter_character.c.character_id).where(
                chapter_character.c.chapter_id == chapter_id)).all()}
    assert "军师" in names and "顾临舟" in names
    assert cast_ids == {int(character)}


def test_plan_prefills_contract_and_character_entry_state(novel):
    project = novel["project"]
    character = novel["create"](
        "characters", project_id=project, name="顾临舟", role="主角", summary="主角")
    cast = [ChapterPlanCast(character_id=character, name="顾临舟", presence="present",
                            importance="protagonist", action="潜入旧城")]
    chapter1 = _plan(title="旧城密信", cast=cast)
    second_theme = "旧盟线索浮现，主角发现军师另有布置，决定反向试探，牵出新的交易与对手"
    chapter2 = _plan(title="旧盟线索", theme=second_theme, cast=cast)
    receipt = writing.save_chapter_plan(
        novel["engine"], project, novel["volume"], 1, ChapterPlanDraft(chapters=[chapter1, chapter2]))
    first_id, second_id = [entry.chapter_id for entry in receipt.chapters]
    first_plan = load_chapter_plan(novel["engine"], first_id)
    second_plan = load_chapter_plan(novel["engine"], second_id)
    assert first_plan["contract"]["current"] == _theme()
    assert first_plan["contract"]["next"] == second_theme
    assert first_plan["contract"]["prefilled"] is True
    assert second_plan["contract"]["previous"] == _theme()
    first_contract = build_chapter_contract(novel["engine"], project, first_id)
    assert first_contract["current"] == _theme()
    assert first_contract["next"] == second_theme
    assert first_contract["entry_state"][0]["current_state"] == "本章首次出场：潜入旧城"
    second_contract = build_chapter_contract(novel["engine"], project, second_id)
    assert second_contract["previous"] == _theme()
    assert second_contract["entry_state"][0]["current_state"] == "上一章规划动作：潜入旧城"
    # 旧章节（迁移前保存）契约可能为空；打开/生成前的轻量回填也能恢复。
    writing.merge_chapter_plan(novel["engine"], first_id, contract={})
    filled = writing.prefill_chapter_contract(novel["engine"], project, first_id)
    assert filled["current"] == _theme()
    assert filled["next"] == second_theme


def test_chapter_plan_saves_arc_thread_and_scene_granularity(novel):
    project = novel["project"]
    plan = _plan(
        title="听证夜的法槌",
        parent_node_id="node-1",
        arc_id="arc-1",
        chapter_function="公开立威",
        thread_ids=["thread-1"],
        scenes=[ChapterPlanScene(
            name="听证厅", action="主角公开残证", scene_goal="当众证明样本活性",
            opposing_force="顾执礼", information_gap="测仪读数其实是追踪信标",
            scene_turn="数据反转", scene_exit="裁判同意复核",
            beats=[ChapterSceneBeat(beat_type="揭秘", who="叶小满",
                                    information="读数里藏着星纹", result="局势反转")])])
    receipt = writing.save_chapter_plan(
        novel["engine"], project, novel["volume"], 1, ChapterPlanDraft(chapters=[plan]))
    saved = load_chapter_plan(novel["engine"], receipt.chapters[0].chapter_id)
    assert saved["parent_node_id"] == "node-1"
    assert saved["arc_id"] == "arc-1"
    assert saved["chapter_function"] == "公开立威"
    assert saved["thread_ids"] == ["thread-1"]
    assert saved["scenes"][0]["scene_goal"] == "当众证明样本活性"
    assert saved["scenes"][0]["beats"][0]["information"] == "读数里藏着星纹"


def test_contract_agent_is_a_separate_call(novel, monkeypatch):
    project = novel["project"]
    plan = _plan(cast=[])
    receipt = writing.save_chapter_plan(
        novel["engine"], project, novel["volume"], 1, ChapterPlanDraft(chapters=[plan]))
    chapter_id = receipt.chapters[0].chapter_id
    calls = []

    async def fake_generate(role, context, payload=None):
        calls.append(role)
        assert context["chapter_plan"]["theme"] == _theme()
        return ChapterContractDraft(
            previous="上一章还在路上", current="本章取得密信",
            next="下一章寻找旧盟", goal="确认预言",
            must_events=["取得密信"], exit_state="决定寻找旧盟")

    monkeypatch.setattr(writing, "generate", fake_generate)
    warnings = asyncio.run(writing.fill_chapter_contracts(
        [{"chapter_id": chapter_id, "chapter_number": 1}], None, novel["engine"], project))
    assert warnings == [] and calls == [writing.agents.CHAPTER_CONTRACT]
    saved = load_chapter_plan(novel["engine"], chapter_id)
    assert saved["contract"]["next"] == "下一章寻找旧盟"
    contract = build_chapter_contract(novel["engine"], project, chapter_id)
    assert contract["previous"] == "上一章还在路上"
    assert contract["goal"] == "确认预言"
    assert contract["source"] == "ai_derived_chapter_contract"


def test_theme_length_validation():
    assert writing.chapter_plan_theme_problem(_theme()) is None
    assert "30—70" in writing.chapter_plan_theme_problem("太短")
    assert "30—70" in writing.chapter_plan_theme_problem("很长" * 60)


def test_character_constraints_include_age_and_weapon():
    constraints = writing.character_constraints([{
        "name": "夏长宁", "age": "24", "appearance": "腰间挂一柄无鞘短刀",
        "abilities": "炼气巅峰", "weakness": "左肩旧伤",
    }])
    assert constraints[0]["name"] == "夏长宁"
    joined = "；".join(constraints[0]["constraints"])
    assert "年龄固定为 24" in joined
    assert "无鞘短刀" in joined
