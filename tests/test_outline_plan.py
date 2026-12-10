"""P1 大纲规划：简报组装、生成后对照与台账抽取。"""

from api.outline_plan import (brief_plot_progression, build_ledger, compose_brief,
                             normalize_text, validate_outline_brief)
from api.writing_schemas import BeatDraft, OutlineDraft, VolumeDraft


DIRECTION = {
    "function": "兑现/验证", "headline": "用破障术解决旧港麻烦，却引来监察司",
    "main_conflict": "主角想验证新能力，监察司要把他纳入管控",
    "opponent": "监察司", "key_events": ["当众使用破障术", "被监察司记录"],
    "ending_hook": "监察司背后另有更高层",
}
SKELETON = {
    "function": "兑现/验证", "theme": "证明能力，付出代价",
    "stages": [
        {"index": 1, "goal": "小范围验证", "obstacle": "同行质疑", "result": "成功但留下把柄",
         "payoff": ["破障术"], "hook": "监察司注意到他"},
        {"index": 2, "goal": "对抗监察司", "obstacle": "能力被克制", "result": "失败并暴露身份",
         "payoff": [], "hook": "更高层出现"},
    ],
    "ending_state": "赢下局部，暴露更大目标",
}


def _artifact(*beats):
    return OutlineDraft(summary="主线", central_conflict="冲突", themes="主题", volumes=[
        VolumeDraft(title="第一卷", summary="摘要", protagonist_goal="目标", main_conflict="冲突",
                    climax="高潮", ending_hook="钩子", beats=list(beats))])


def test_compose_brief_keeps_stages_events_and_word_range():
    brief = compose_brief(volume_number=2, direction=DIRECTION, skeleton=SKELETON, word_range=(20000, 30000))
    assert brief["volume_number"] == 2
    assert [stage["index"] for stage in brief["stages"]] == [1, 2]
    assert brief["stages"][0]["payoff"] == ["破障术"]
    assert brief["must_events"] == ["当众使用破障术", "被监察司记录"]
    assert brief["word_range"] == [20000, 30000]
    assert brief["ending_hook"] == "监察司背后另有更高层"


def test_validate_outline_brief_reports_missing_stage_event_and_forbidden_item():
    brief = compose_brief(volume_number=2, direction=DIRECTION, skeleton=SKELETON)
    brief["must_not"] = ["主角死亡"]
    artifact = _artifact(
        BeatDraft(title="当众使用破障术", summary="主角当众施术，主角死亡只是传言", stage_index=1),
    )
    check = validate_outline_brief(artifact, brief)
    assert check["missing_stages"] == [2]
    assert check["missing_events"] == ["被监察司记录"]
    assert check["forbidden_hits"] == ["主角死亡"]
    assert check["failed"] is True


def test_validate_outline_brief_passes_when_all_items_covered():
    brief = compose_brief(volume_number=2, direction=DIRECTION, skeleton=SKELETON)
    artifact = _artifact(
        BeatDraft(title="当众使用破障术", summary="主角在旧港当众施术，被监察司记录", stage_index=1),
        BeatDraft(title="能力被克制", summary="监察司压制他的破障术，身份暴露", stage_index=2),
    )
    check = validate_outline_brief(artifact, brief)
    assert check == {"stage_count": 2, "stage_covered": 2, "missing_stages": [],
                     "missing_events": [], "forbidden_hits": [],
                     "cast_expected": 0, "missing_cast": [], "failed": False}


def test_validate_outline_brief_skips_without_brief():
    assert validate_outline_brief(_artifact(BeatDraft(title="节点", summary="摘要")), None) is None


def test_expand_cast_slots_and_merge_must_cast():
    from api.outline_plan import expand_cast_slots, merge_must_cast

    slots = expand_cast_slots([
        {"slot": "反派", "count": 2, "function": "压制验证", "faction": "监察司", "stages": [2]},
        {"slot": "引路人", "count": 1, "function": "带入新地图", "faction": "", "stages": [1]},
    ])
    assert [slot["slot"] for slot in slots] == ["反派", "反派", "引路人"]
    must_cast = merge_must_cast(slots, [11, 12, 13])
    assert must_cast[1] == {"character_id": 12, "role": "反派", "stages": [2]}
    assert must_cast[2]["role"] == "引路人"


def test_save_cast_factions_dedupes_existing_and_unrequested():
    from test_writing_workflow import create_test_db
    from api.novel_tables import tables
    from api.outline_plan import save_cast_factions
    from api.writing_schemas import CharacterFactionDraft, FactionDraftList

    engine = create_test_db()
    with engine.begin() as connection:
        connection.execute(tables["novel_project"].insert().values(
            id=1, genre="玄幻", setting="大陆", tone="热血", target_length="长篇",
            protagonist_goal="变强", title="测试书"))
        connection.execute(tables["novel_world"].insert().values(
            id=1, project_id=1, title="世界", summary="概要", era="古代", rules="规则",
            cultures="", is_current=True))
        connection.execute(tables["novel_faction"].insert().values(
            id=1, world_id=1, name="灵脉商会", summary="已有势力", faction_type="", goal="",
            leader="", territory="", strengths="", weaknesses="", relationships=""))
    artifact = FactionDraftList(factions=[
        CharacterFactionDraft(name="监察司", summary="官方监管"),
        CharacterFactionDraft(name="灵脉商会", summary="重复"),
        CharacterFactionDraft(name="未申请势力", summary="不在需求单"),
    ])
    needs = [{"mode": "new", "name": "监察司"}]
    saved = save_cast_factions(engine, 1, needs, artifact)
    assert saved["created"] == ["监察司"]
    assert set(saved["skipped"]) == {"灵脉商会", "未申请势力"}
    again = save_cast_factions(engine, 1, needs, artifact)
    assert again["created"] == [] and again["skipped"] == ["监察司", "灵脉商会", "未申请势力"]


def test_update_and_load_plan_brief_round_trip():
    from test_writing_workflow import create_test_db
    from api.novel_tables import tables
    from api.outline_plan import load_plan_brief, update_plan_brief
    import json

    engine = create_test_db()
    with engine.begin() as connection:
        connection.execute(tables["novel_project"].insert().values(
            id=1, genre="玄幻", setting="大陆", tone="热血", target_length="长篇",
            protagonist_goal="变强", title="测试书"))
        connection.execute(tables["novel_outline"].insert().values(
            id=1, project_id=1, version_no=1, summary="主线", central_conflict="冲突", themes=""))
        connection.execute(tables["novel_outline_volume"].insert().values(
            id=1, outline_id=1, volume_number=2, title="第二卷", summary="卷摘要",
            protagonist_goal="目标", main_conflict="冲突", climax="高潮", ending_hook="钩子",
            plan_brief=json.dumps({"theme": "验证旧票"}, ensure_ascii=False)))
    updated = update_plan_brief(engine, 1, must_cast=[{"character_id": 7, "role": "反派", "stages": [2]}])
    assert updated["theme"] == "验证旧票"
    brief = load_plan_brief(engine, 1)
    assert brief["must_cast"][0]["character_id"] == 7


def test_supporting_prompt_mentions_requirements_mode():
    from agents import writing_agents as agents

    prompt, _ = agents.build_prompt(agents.SUPPORTING_CHARACTERS, {
        "project": {"genre": "玄幻"}, "request": {}, "characters": [], "volumes": [],
    })
    assert "request.requirements" in prompt and "不得生成槽位之外的角色" in prompt


def test_brief_plot_progression_renders_each_stage():
    brief = compose_brief(volume_number=2, direction=DIRECTION, skeleton=SKELETON)
    text = brief_plot_progression(brief)
    assert text.startswith("阶段1：目标 小范围验证")
    assert "阶段2：目标 对抗监察司" in text
    assert "需兑现 破障术" in text


def test_compose_brief_keeps_cast_and_faction_requirements():
    requirements = {
        "characters": [{"slot": "反派", "count": 1, "function": "压制验证", "faction": "监察司",
                        "stages": [2], "traits": ["掌握克制手段"]}],
        "factions": [{"mode": "new", "name": "监察司", "goal": "管控主角"},
                     {"mode": "reuse", "name": "灵脉商会"}],
    }
    brief = compose_brief(volume_number=2, direction=DIRECTION, skeleton=SKELETON,
                          requirements=requirements)
    assert brief["cast_requirements"] == [{
        "slot": "反派", "count": 1, "function": "压制验证", "faction": "监察司",
        "stages": [2], "traits": ["掌握克制手段"]}]
    assert [item["mode"] for item in brief["faction_requirements"]] == ["new", "reuse"]


def test_outline_prompt_includes_cast_and_faction_requirements():
    from agents import writing_agents as agents

    brief = compose_brief(volume_number=2, direction=DIRECTION, skeleton=SKELETON, requirements={
        "characters": [{"slot": "反派", "count": 1, "function": "压制验证", "faction": "监察司", "stages": [2]}],
        "factions": [{"mode": "new", "name": "监察司"}, {"mode": "reuse", "name": "灵脉商会"}],
    })
    prompt, _ = agents.build_prompt(agents.OUTLINE, {
        "project": {"genre": "玄幻"}, "request": {}, "plan_brief": brief,
    })
    assert "1 位反派：压制验证" in prompt
    assert "本卷复用势力：灵脉商会" in prompt
    assert "本卷新增势力：监察司" in prompt


def test_compose_brief_keeps_foreshadow_intent():
    brief = compose_brief(volume_number=2, direction=DIRECTION, skeleton=SKELETON,
                          consume_foreshadow_ids=[5, 8])
    assert brief["foreshadow_intent"]["consume"] == [5, 8]


def test_chapter_plan_prompt_includes_foreshadow_intent():
    from agents import writing_agents as agents

    prompt, _ = agents.build_prompt(agents.PLAN_CHAPTER, {
        "project": {"genre": "玄幻"}, "request": {},
        "foreshadow_intent": {"consume": [{"id": 5, "title": "旧礼单"}]},
    })
    assert "本卷伏笔意向" in prompt
    assert "伏笔 ID 5《旧礼单》" in prompt


def test_ledger_snapshot_round_trip_and_overwrite():
    from test_writing_workflow import create_test_db
    from api.novel_tables import tables
    from api.outline_plan import load_ledger_snapshot, save_ledger_snapshot

    engine = create_test_db()
    with engine.begin() as connection:
        connection.execute(tables["novel_project"].insert().values(
            id=1, genre="玄幻", setting="大陆", tone="热血", target_length="长篇",
            protagonist_goal="变强", title="测试书"))
    assert save_ledger_snapshot(engine, 1, 2, {"volume_number": 2, "ending_hook": "钩子"})
    assert load_ledger_snapshot(engine, 1, 2)["ending_hook"] == "钩子"
    assert save_ledger_snapshot(engine, 1, 2, {"volume_number": 2, "ending_hook": "新钩子"})
    assert load_ledger_snapshot(engine, 1, 2)["ending_hook"] == "新钩子"
    assert load_ledger_snapshot(engine, 1, 3) is None


def test_attach_cast_to_volume_creates_rows_and_ignores_foreign():
    from sqlalchemy import select
    from test_writing_workflow import create_test_db
    from api.novel_tables import tables
    from api.outline_plan import attach_cast_to_volume

    engine = create_test_db()
    with engine.begin() as connection:
        for project_id in (1, 2):
            connection.execute(tables["novel_project"].insert().values(
                id=project_id, genre="玄幻", setting="大陆", tone="热血", target_length="长篇",
                protagonist_goal="变强", title=f"测试书{project_id}"))
        connection.execute(tables["novel_outline"].insert().values(
            id=1, project_id=1, version_no=1, summary="主线", central_conflict="冲突", themes=""))
        connection.execute(tables["novel_outline_volume"].insert().values(
            id=1, outline_id=1, volume_number=2, title="第二卷", summary="卷摘要",
            protagonist_goal="目标", main_conflict="冲突", climax="高潮", ending_hook="钩子"))
        for character_id, project_id in ((1, 1), (2, 2)):
            connection.execute(tables["novel_character"].insert().values(
                id=character_id, project_id=project_id, name=f"角色{character_id}", role="配角",
                summary="", personality="", background="", goal="", motivation="", weakness="",
                character_arc="", abilities=""))
    attached = attach_cast_to_volume(engine, 1, 1, [
        {"character_id": 1, "role": "反派", "stages": [2, 3], "scenes": ""},
        {"character_id": 2, "role": "外来角色", "scenes": "不应接入"},
    ])
    assert attached == [1]
    with engine.begin() as connection:
        rows = connection.execute(select(tables["novel_volume_character"]).where(
            tables["novel_volume_character"].c.volume_id == 1)).mappings().all()
    assert len(rows) == 1 and rows[0]["character_id"] == 1
    assert "反派" in rows[0]["scenes"] and "阶段 2、3" in rows[0]["scenes"]
    assert attach_cast_to_volume(engine, 1, 1, [{"character_id": 1, "role": "反派"}]) == []


def test_opening_strategy_reaches_outline_and_plan_prompts():
    from agents import writing_agents as agents

    skeleton = {**SKELETON, "opening_strategy": "事件开场"}
    brief = compose_brief(volume_number=1, direction=DIRECTION, skeleton=skeleton)
    outline_prompt, _ = agents.build_prompt(agents.OUTLINE, {
        "project": {"genre": "玄幻"}, "request": {}, "plan_brief": brief,
    })
    assert "开篇策略（第 1—3 章）：事件开场" in outline_prompt

    plan_prompt, _ = agents.build_prompt(agents.PLAN_CHAPTER, {
        "project": {"genre": "玄幻"}, "request": {}, "opening_strategy": "事件开场",
    })
    assert "本卷开篇策略" in plan_prompt and "第 1—3 章" in plan_prompt

    later_prompt, _ = agents.build_prompt(agents.PLAN_CHAPTER, {
        "project": {"genre": "玄幻"}, "request": {}, "opening_strategy": "事件开场",
        "chapter_plan": {"chapter_number": 5},
    })
    assert "本卷开篇策略" not in later_prompt


def test_validate_outline_brief_reports_missing_cast_without_failing():
    brief = compose_brief(volume_number=2, direction=DIRECTION, skeleton=SKELETON)
    brief["must_events"] = []
    brief["must_cast"] = [{"character_id": 7, "name": "沈青", "role": "反派", "stages": [2]}]
    artifact = _artifact(
        BeatDraft(title="追查旧票", summary="主角独自查线索", stage_index=1),
        BeatDraft(title="对上盐帮", summary="公开证据", stage_index=2),
    )
    check = validate_outline_brief(artifact, brief)
    assert check["cast_expected"] == 1
    assert check["missing_cast"] == ["沈青"]
    assert check["failed"] is False


def test_outline_prompt_names_must_cast_characters():
    from agents import writing_agents as agents

    brief = compose_brief(volume_number=2, direction=DIRECTION, skeleton=SKELETON)
    brief["must_cast"] = [{"character_id": 7, "name": "沈青", "role": "反派", "stages": [2]}]
    prompt, _ = agents.build_prompt(agents.OUTLINE, {
        "project": {"genre": "玄幻"}, "request": {}, "plan_brief": brief,
    })
    assert "必须出现在本卷的角色（按姓名与阶段写进节点）：沈青（反派，阶段 2）" in prompt


def test_compose_brief_keeps_plant_intent():
    brief = compose_brief(volume_number=2, direction=DIRECTION, skeleton=SKELETON,
                          plant=[{"title": "旧船票的日期", "summary": "日期指向事故"}])
    assert brief["foreshadow_intent"]["plant"] == [{"title": "旧船票的日期", "summary": "日期指向事故"}]


def test_chapter_plan_prompt_includes_plant_intent():
    from agents import writing_agents as agents

    prompt, _ = agents.build_prompt(agents.PLAN_CHAPTER, {
        "project": {"genre": "玄幻"}, "request": {},
        "foreshadow_intent": {"plant": [{"title": "旧船票的日期", "summary": "日期指向事故"}]},
    })
    assert "计划新埋以下伏笔" in prompt
    assert "旧船票的日期：日期指向事故" in prompt


def test_match_unbound_cast_requires_full_coverage():
    from api.outline_plan import match_unbound_cast

    unbound = [
        {"character_id": 1, "name": "甲", "role": "配角 · 反派"},
        {"character_id": 2, "name": "乙", "role": "配角 · 引路人"},
    ]
    matched = match_unbound_cast(unbound, [{"slot": "反派", "stages": [2]},
                                           {"slot": "引路人", "stages": [1]}])
    assert [item["character_id"] for item in matched] == [1, 2]
    assert matched[0]["stages"] == [2]
    assert match_unbound_cast(unbound, [{"slot": "反派"}, {"slot": "盟友"}]) is None


def test_unbound_cast_characters_excludes_bound():
    from test_writing_workflow import create_test_db
    from api.novel_tables import tables
    from api.outline_plan import unbound_cast_characters

    engine = create_test_db()
    with engine.begin() as connection:
        connection.execute(tables["novel_project"].insert().values(
            id=1, genre="玄幻", setting="大陆", tone="热血", target_length="长篇",
            protagonist_goal="变强", title="测试书"))
        connection.execute(tables["novel_outline"].insert().values(
            id=1, project_id=1, version_no=1, summary="主线", central_conflict="冲突", themes=""))
        connection.execute(tables["novel_outline_volume"].insert().values(
            id=1, outline_id=1, volume_number=2, title="第二卷", summary="卷摘要",
            protagonist_goal="目标", main_conflict="冲突", climax="高潮", ending_hook="钩子"))
        for character_id, name in ((1, "未接入"), (2, "已接入")):
            connection.execute(tables["novel_character"].insert().values(
                id=character_id, project_id=1, name=name, role="配角 · 反派",
                summary="", personality="", background="", goal="", motivation="", weakness="",
                character_arc="", abilities=""))
        connection.execute(tables["novel_volume_character"].insert().values(
            id=1, volume_id=1, character_id=2, scenes="本卷出场"))
    rows = unbound_cast_characters(engine, 1)
    assert [row["character_id"] for row in rows] == [1]


def test_outline_plan_metrics_counts_briefs_and_rewrites():
    from test_writing_workflow import create_test_db
    from api.novel_tables import tables
    from api.outline_plan import outline_plan_metrics
    import json

    engine = create_test_db()
    with engine.begin() as connection:
        connection.execute(tables["novel_project"].insert().values(
            id=1, genre="玄幻", setting="大陆", tone="热血", target_length="长篇",
            protagonist_goal="变强", title="测试书"))
        for version in (1, 2):
            connection.execute(tables["novel_outline"].insert().values(
                id=version, project_id=1, version_no=version, summary="主线",
                central_conflict="冲突", themes=""))
        check = {"stage_count": 2, "stage_covered": 1, "missing_stages": [2],
                 "missing_events": ["旧票日期被确认"], "forbidden_hits": [],
                 "cast_expected": 1, "cast_attached": 0, "failed": True}
        passed = {"stage_count": 2, "stage_covered": 2, "missing_stages": [],
                  "missing_events": [], "forbidden_hits": [],
                  "cast_expected": 1, "cast_attached": 1, "failed": False}
        for outline_id, brief in ((1, {"theme": "旧", "brief_check": check}),
                                  (2, {"theme": "新", "brief_check": passed})):
            connection.execute(tables["novel_outline_volume"].insert().values(
                id=outline_id, outline_id=outline_id, volume_number=2, title="第二卷",
                summary="摘要", protagonist_goal="目标", main_conflict="冲突",
                climax="高潮", ending_hook="钩子",
                plan_brief=json.dumps(brief, ensure_ascii=False)))
        connection.execute(tables["novel_outline_volume"].insert().values(
            id=3, outline_id=2, volume_number=3, title="第三卷", summary="摘要",
            protagonist_goal="目标", main_conflict="冲突", climax="高潮", ending_hook="钩子"))
    metrics = outline_plan_metrics(engine, 1)
    assert metrics["supported"] is True
    assert metrics["volumes"] == 3 and metrics["distinct_volumes"] == 2
    assert metrics["rewritten_volumes"] == 1 and metrics["rewrite_rate"] == 0.5
    assert metrics["volumes_with_brief"] == 2
    assert metrics["checked"] == 2 and metrics["check_pass"] == 1 and metrics["check_fail"] == 1
    assert metrics["stage_expected"] == 4 and metrics["stage_covered"] == 3
    assert metrics["stage_coverage"] == 0.75
    assert metrics["missing_events"] == 1
    assert metrics["cast_expected"] == 2 and metrics["cast_attached"] == 1


def test_match_unbound_cast_slots_supports_partial_matches():
    from api.outline_plan import match_unbound_cast_slots

    unbound = [{"character_id": 1, "name": "甲", "role": "配角 · 反派"}]
    matched = match_unbound_cast_slots(unbound, [{"slot": "反派"}, {"slot": "引路人"}])
    assert matched[0]["character_id"] == 1
    assert matched[1] is None


def test_cleanup_unbound_cast_deletes_only_unused():
    from sqlalchemy import select
    from test_writing_workflow import create_test_db
    from api.novel_tables import tables
    from api.outline_plan import cleanup_unbound_cast

    engine = create_test_db()
    with engine.begin() as connection:
        connection.execute(tables["novel_project"].insert().values(
            id=1, genre="玄幻", setting="大陆", tone="热血", target_length="长篇",
            protagonist_goal="变强", title="测试书"))
        connection.execute(tables["novel_outline"].insert().values(
            id=1, project_id=1, version_no=1, summary="主线", central_conflict="冲突", themes=""))
        connection.execute(tables["novel_outline_volume"].insert().values(
            id=1, outline_id=1, volume_number=2, title="第二卷", summary="卷摘要",
            protagonist_goal="目标", main_conflict="冲突", climax="高潮", ending_hook="钩子"))
        for character_id, name in ((1, "残留"), (2, "已接入")):
            connection.execute(tables["novel_character"].insert().values(
                id=character_id, project_id=1, name=name, role="配角 · 反派",
                summary="", personality="", background="", goal="", motivation="", weakness="",
                character_arc="", abilities=""))
        connection.execute(tables["novel_volume_character"].insert().values(
            id=1, volume_id=1, character_id=2, scenes="本卷出场"))
    assert cleanup_unbound_cast(engine, 1) == [1]
    with engine.begin() as connection:
        left = connection.execute(select(tables["novel_character"].c.id)).scalars().all()
    assert left == [2]


def test_normalize_text_ignores_spacing_and_punctuation():
    assert normalize_text("当众，使用 破障术！") == normalize_text("当众使用破障术")


def test_outline_prompt_includes_confirmed_brief():
    from agents import writing_agents as agents

    brief = compose_brief(volume_number=2, direction=DIRECTION, skeleton=SKELETON)
    prompt, _ = agents.build_prompt(agents.OUTLINE, {
        "project": {"genre": "玄幻"}, "request": {}, "plan_brief": brief,
    })
    assert "本卷规划简报" in prompt
    assert "阶段1：目标=小范围验证" in prompt
    assert "必含事件" in prompt and "当众使用破障术" in prompt
    assert "stage_index" in prompt


def test_build_ledger_extracts_previous_volume_state():
    from test_writing_workflow import create_test_db
    from api.novel_tables import tables
    from db.character_progress import character_progress
    from db.foreshadows import foreshadow

    engine = create_test_db()
    with engine.begin() as connection:
        connection.execute(tables["novel_project"].insert().values(
            id=1, genre="玄幻", setting="大陆", tone="热血", target_length="长篇",
            protagonist_goal="变强", title="测试书"))
        connection.execute(tables["novel_world"].insert().values(
            id=1, project_id=1, title="世界", summary="世界概要", era="古代", rules="规则",
            cultures="文化", is_current=True))
        connection.execute(tables["novel_outline"].insert().values(
            id=1, project_id=1, version_no=1, summary="主线", central_conflict="冲突", themes="主题"))
        connection.execute(tables["novel_outline_volume"].insert().values(
            id=1, outline_id=1, volume_number=1, title="第一卷", summary="卷摘要",
            protagonist_goal="目标", main_conflict="冲突", climax="高潮", ending_hook="卷末钩子"))
        connection.execute(tables["novel_plot_beat"].insert().values(
            id=1, volume_id=1, sort_order=1, title="节点一", summary="节点摘要", foreshadowing=""))
        connection.execute(tables["novel_chapter"].insert().values(
            id=1, project_id=1, volume_id=1, chapter_number=1, title="第一章",
            summary="计划摘要", content="正文", word_count=1200, status="draft"))
        connection.execute(foreshadow.insert().values(
            id=1, project_id=1, title="旧礼单", category="item", status="planted",
            summary="伏笔摘要", details="", planted_chapter_id=1))
        connection.execute(tables["novel_character"].insert().values(
            id=1, project_id=1, name="沈青", role="主角", summary="", personality="",
            background="", goal="", motivation="", weakness="", character_arc="", abilities=""))
        connection.execute(character_progress.insert().values(
            id=1, project_id=1, chapter_id=1, character_id=1, content_hash="x" * 64,
            actions="夺回线索", current_state="受伤但握有证据", relationships="", evidence="[]"))
        connection.execute(tables["novel_fact"].insert().values(
            id=1, project_id=1, name="破障术", category="term", value="可在低潮时破障",
            first_chapter=1))

    ledger = build_ledger(engine, 1, 2)
    assert ledger["volume_number"] == 2
    assert ledger["previous_volume"]["title"] == "第一卷"
    assert ledger["ending_hook"] == "卷末钩子"
    assert ledger["rhythm"]["chapters"] == 1 and ledger["rhythm"]["words"] == 1200
    assert ledger["character_states"][0]["current_state"] == "受伤但握有证据"
    assert ledger["open_items"][0]["title"] == "旧礼单" and ledger["open_items"][0]["planted_chapter"] == 1
    assert ledger["facts"][0]["name"] == "破障术"
    assert ledger["beats"][0]["title"] == "节点一"


def test_validate_outline_brief_reports_missing_faction():
    brief = compose_brief(volume_number=2, direction=DIRECTION, skeleton=SKELETON)
    brief["faction_requirements"] = [{"mode": "reuse", "name": "盐帮"}]
    artifact = _artifact(
        BeatDraft(title="当众使用破障术", summary="主角在旧港当众施术，被监察司记录", stage_index=1),
        BeatDraft(title="能力被克制", summary="监察司压制他的破障术，身份暴露", stage_index=2),
    )
    check = validate_outline_brief(artifact, brief)
    assert check["missing_factions"] == ["盐帮"]
    assert check["failed"] is True
