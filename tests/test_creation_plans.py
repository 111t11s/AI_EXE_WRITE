import asyncio
import json

import pytest
from sqlalchemy import select

from agents import writing_agents as agents
from api import generation_jobs
from api import novel_writing_api as writing_api
from api.novel_tables import tables
from api.creation_allocation import allocation_brief, allocation_coverage_errors

from api.writing_schemas import (StageConstruction, CreationDiscussionReply, CreationCharacterDraft, CreationCharacterDraftList,
                                 CreationFactionDraft, CreationFactionDraftList, CreationWorldSeed,
                                 CreationDiscussionReply, CreationAllocation, CreationVolumePlan, CreationCharacterArc, CreationFactionGoal,
                                 CreationSeedOptionList, CreationContinuationOption, CreationWorldSeedList,
                                 CreationWorldSeed,
                                 CreationContinuationOptionList,
                                 CreationCalibration, CreationCalibrationFinding, CreationCalibrationAdjustment)
from api.writing_schemas import (CreationCharacterRoster, CreationRosterCharacter, CreationOutlineFlow,
                                 CreationRosterFaction, CreationFlowNode, CreationFlowCharacterPath)
from db.creation_plans import creation_entity
from test_character_generation import novel  # noqa: F401 - pytest fixture
from test_outline_single_volume import artifact as single_volume_artifact


def creation_outline_artifact():
    from api.writing_schemas import BeatDraft, OutlineDraft, VolumeDraft
    return OutlineDraft(
        summary="灵脉调查", central_conflict="灵脉反噬", themes="记忆与代价",
        volumes=[VolumeDraft(
            title="第1卷", summary="调查灵脉", protagonist_goal="查清灵脉来历",
            main_conflict="势力争夺", climax="灵脉井暴走", ending_hook="新势力介入",
            beats=[
                BeatDraft(title="入局", summary="第1卷目标 灵脉井异动 角色0 势力0", stage_index=1),
                BeatDraft(title="推进", summary="推进本卷目标 角色0 势力0", stage_index=2),
                BeatDraft(title="收束", summary="收束本卷 灵脉井异动 角色0 势力0", stage_index=3),
            ])])


SEED = {
    "core_concept": "灵气复苏后，旧城地下埋着会呼吸的灵脉",
    "era": "近未来的旧城，灵气复苏第七年",
    "tone": "冷峻、克制、带一点黑色幽默",
    "rules": ["灵脉会回应人的执念", "每次借用灵脉都要偿还一段记忆", "灵脉一旦被唤醒就无法重新沉睡"],
    "power_system": "灵脉借力：以记忆为代价短时间改写现实，记忆缺口会被他人填入",
    "constraints": ["旧城之外的人无法感知灵脉", "灵脉核心不能被两个人同时触碰"],
    "taboo": "不能对灵脉说出真名",
    "hook": "主角在拆迁现场听见地下传来自己的心跳",
    "summary": "一座靠灵脉运转的旧城，所有力量都要用记忆交换，主角必须在忘记自己之前查清灵脉的来历。",
}


def test_creation_plan_is_created_for_project(novel):
    response = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["project_id"] == novel["project"]
    assert plan["stage"] == "world_seed"
    assert plan["world_seed"] is None


def test_creation_plan_saves_world_seed_and_reads_it_back(novel):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    response = novel["client"].put(
        f"/api/v1/creation-plans/{plan['id']}/world-seed", json=SEED,
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    saved = response.json()["world_seed"]
    assert saved["core_concept"] == SEED["core_concept"]
    assert len(saved["rules"]) == 3
    again = novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}",
        headers=novel["headers"]["writer"]).json()
    assert again["world_seed"]["hook"] == SEED["hook"]


def test_creation_plan_is_scoped_to_account(novel):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    response = novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}",
        headers=novel["headers"]["other"])
    assert response.status_code == 404


def test_world_seed_requires_at_least_three_rules():
    with pytest.raises(ValueError):
        CreationWorldSeed(**{**SEED, "rules": SEED["rules"][:2]})


def test_world_seed_rejects_extra_fields():
    with pytest.raises(ValueError):
        CreationWorldSeed(**SEED, factions=[])


def test_world_seed_task_saves_seed(novel, monkeypatch):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: CreationWorldSeed(**SEED))
    response = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/world-seed/tasks",
        json={"instruction": "偏冷峻"}, headers=novel["headers"]["writer"])
    assert response.status_code == 202, response.text
    job = response.json()
    result = asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    assert result["core_concept"] == SEED["core_concept"]
    saved = novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}",
        headers=novel["headers"]["writer"]).json()
    assert saved["world_seed"]["hook"] == SEED["hook"]


def faction_drafts():
    return CreationFactionDraftList(factions=[
        CreationFactionDraft(
            name=f"势力{index}", goal="争夺灵脉控制权",
            history="三十年前发现灵脉；二十年前第一次争夺；十年前签下停战约；如今停战约即将到期。",
            resources="旧城地下通道与两座灵脉井", internal_conflicts="主战派与保守派互相牵制",
            current_pressure="停战约到期，外部势力开始渗透",
            relations=[{"target": "势力1", "relation": "敌对", "summary": "争夺同一口灵脉井"}],
            hooks=["停战约原件失踪", "灵脉井最近开始反噬"])
        for index in range(3)
    ])


def character_drafts():
    return CreationCharacterDraftList(characters=[
        CreationCharacterDraft(
            name=f"角色{index}", role="主角" if index == 0 else "重要配角",
            gender="男" if index % 2 == 0 else "女", age="二十多岁",
            faction="势力0", motivation="查清灵脉与自己的关系",
            conflict="每借一次灵脉就失去一段记忆", arc="从逃避到主动承担",
            secret="自己的出生与灵脉核心有关", autobiography="他出生在旧城拆迁区，" + "灵脉的记忆一遍遍改写他的童年。" * 60,
            relations=[{"target": "角色1", "relation": "互相利用", "summary": "都隐瞒了关键记忆"}],
            hooks=["听见地下心跳", "旧照片里多出一个人"])
        for index in range(4)
    ])


def test_creation_factions_task_saves_drafts(novel, monkeypatch):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    novel["client"].put(f"/api/v1/creation-plans/{plan['id']}/world-seed", json=SEED,
                        headers=novel["headers"]["writer"])
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: faction_drafts())
    response = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/factions/tasks", json={},
        headers=novel["headers"]["writer"])
    assert response.status_code == 202, response.text
    job = response.json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    items = novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}/entities?kind=faction",
        headers=novel["headers"]["writer"]).json()["items"]
    assert len(items) == 3
    assert items[0]["draft"]["goal"] == "争夺灵脉控制权"
    assert items[0]["version"] == 1
    plan = novel["client"].get(f"/api/v1/creation-plans/{plan['id']}",
                               headers=novel["headers"]["writer"]).json()
    assert plan["stage"] == "factions"


def test_creation_characters_require_factions(novel):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    novel["client"].put(f"/api/v1/creation-plans/{plan['id']}/world-seed", json=SEED,
                        headers=novel["headers"]["writer"])
    response = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/characters/tasks", json={},
        headers=novel["headers"]["writer"])
    assert response.status_code == 409


def test_creation_entity_manual_update_and_lock(novel, monkeypatch):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    novel["client"].put(f"/api/v1/creation-plans/{plan['id']}/world-seed", json=SEED,
                        headers=novel["headers"]["writer"])
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: faction_drafts())
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/factions/tasks", json={},
        headers=novel["headers"]["writer"]).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    entity = novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}/entities?kind=faction",
        headers=novel["headers"]["writer"]).json()["items"][0]
    draft = {**entity["draft"], "goal": "改为守住灵脉井"}
    response = novel["client"].put(
        f"/api/v1/creation-plans/{plan['id']}/entities/{entity['id']}", json={"draft": draft},
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert response.json()["version"] == 2
    with novel["engine"].begin() as connection:
        connection.execute(creation_entity.update().where(
            creation_entity.c.id == entity["id"]).values(locked=True))
    response = novel["client"].put(
        f"/api/v1/creation-plans/{plan['id']}/entities/{entity['id']}", json={"draft": draft},
        headers=novel["headers"]["writer"])
    assert response.status_code == 409


def test_creation_entity_rejects_invalid_draft(novel):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    response = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/factions/tasks", json={},
        headers=novel["headers"]["writer"])
    assert response.status_code == 409  # 没有世界观种子


def test_creation_characters_task_saves_autobiographies(novel, monkeypatch):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    novel["client"].put(f"/api/v1/creation-plans/{plan['id']}/world-seed", json=SEED,
                        headers=novel["headers"]["writer"])
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: faction_drafts())
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/factions/tasks", json={},
        headers=novel["headers"]["writer"]).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: character_drafts())
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/characters/tasks", json={},
        headers=novel["headers"]["writer"]).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    items = novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}/entities?kind=character",
        headers=novel["headers"]["writer"]).json()["items"]
    assert len(items) == 4
    assert len(items[0]["draft"]["autobiography"]) >= 600
    assert sum(bool(item["draft"].get("is_protagonist")) for item in items) == 1
    assert items[0]["draft"]["is_protagonist"] is True
    plan = novel["client"].get(f"/api/v1/creation-plans/{plan['id']}",
                               headers=novel["headers"]["writer"]).json()
    assert plan["stage"] == "characters"


def test_creation_entity_rewrite_task_updates_version(novel, monkeypatch):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    novel["client"].put(f"/api/v1/creation-plans/{plan['id']}/world-seed", json=SEED,
                        headers=novel["headers"]["writer"])
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: faction_drafts())
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/factions/tasks", json={},
        headers=novel["headers"]["writer"]).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    entity = novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}/entities?kind=faction",
        headers=novel["headers"]["writer"]).json()["items"][0]
    changed = {**entity["draft"], "goal": "改为守住灵脉井"}
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: CreationFactionDraft(**changed))
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/entities/{entity['id']}/rewrite/tasks",
        json={"instruction": "目标改保守"}, headers=novel["headers"]["writer"]).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    saved = novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}/entities?kind=faction",
        headers=novel["headers"]["writer"]).json()["items"][0]
    assert saved["draft"]["goal"] == "改为守住灵脉井"
    assert saved["version"] == 2


def test_creation_version_history_and_restore(novel, monkeypatch):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    novel["client"].put(f"/api/v1/creation-plans/{plan['id']}/world-seed", json=SEED,
                        headers=novel["headers"]["writer"])
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: faction_drafts())
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/factions/tasks", json={},
        headers=novel["headers"]["writer"]).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    entity = novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}/entities?kind=faction",
        headers=novel["headers"]["writer"]).json()["items"][0]
    versions = novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}/entities/{entity['id']}/versions",
        headers=novel["headers"]["writer"]).json()["items"]
    assert len(versions) == 1 and versions[0]["version"] == 1
    changed = {**entity["draft"], "goal": "改为守住灵脉井"}
    novel["client"].put(f"/api/v1/creation-plans/{plan['id']}/entities/{entity['id']}",
                        json={"draft": changed}, headers=novel["headers"]["writer"])
    restored = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/entities/{entity['id']}/versions/1/restore",
        headers=novel["headers"]["writer"])
    assert restored.status_code == 200, restored.text
    assert restored.json()["draft"]["goal"] == entity["draft"]["goal"]
    assert restored.json()["version"] == 3


def test_creation_lock_blocks_edit_and_unlock_restores(novel, monkeypatch):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    novel["client"].put(f"/api/v1/creation-plans/{plan['id']}/world-seed", json=SEED,
                        headers=novel["headers"]["writer"])
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: faction_drafts())
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/factions/tasks", json={},
        headers=novel["headers"]["writer"]).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    entity = novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}/entities?kind=faction",
        headers=novel["headers"]["writer"]).json()["items"][0]
    locked = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/entities/{entity['id']}/lock",
        json={"locked": True}, headers=novel["headers"]["writer"])
    assert locked.status_code == 200 and locked.json()["locked"] is True
    blocked = novel["client"].put(
        f"/api/v1/creation-plans/{plan['id']}/entities/{entity['id']}",
        json={"draft": entity["draft"]}, headers=novel["headers"]["writer"])
    assert blocked.status_code == 409
    unlocked = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/entities/{entity['id']}/lock",
        json={"locked": False}, headers=novel["headers"]["writer"])
    assert unlocked.status_code == 200 and unlocked.json()["locked"] is False


def test_creation_discussion_saves_reply_and_revision(novel, monkeypatch):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    novel["client"].put(f"/api/v1/creation-plans/{plan['id']}/world-seed", json=SEED,
                        headers=novel["headers"]["writer"])
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: faction_drafts())
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/factions/tasks", json={},
        headers=novel["headers"]["writer"]).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    entity = novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}/entities?kind=faction",
        headers=novel["headers"]["writer"]).json()["items"][0]
    changed = {**entity["draft"], "goal": "改为主动争夺灵脉井"}
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: CreationDiscussionReply(
        reply="可以把目标改得更主动。", questions=[], draft=changed))
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/entities/{entity['id']}/messages/tasks",
        json={"message": "目标改主动"}, headers=novel["headers"]["writer"]).json()
    result = asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    assert result["changed"] is True and result["reply"]
    messages = novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}/entities/{entity['id']}/messages",
        headers=novel["headers"]["writer"]).json()["items"]
    assert [item["role"] for item in messages] == ["user", "assistant"]
    saved = novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}/entities?kind=faction",
        headers=novel["headers"]["writer"]).json()["items"][0]
    assert saved["draft"]["goal"] == "改为主动争夺灵脉井"
    assert saved["version"] == 2


def allocation_artifact():
    return CreationAllocation(summary="三卷逐层揭开灵脉来历。", volumes=[
        CreationVolumePlan(
            volume_number=index, title=f"第{index}卷", goal=f"第{index}卷目标",
            main_conflict="灵脉反噬与势力争夺", climax="灵脉井公开暴走", ending_hook="新的势力介入",
            pacing="前段调查，中段冲突升级，卷末反转",
            character_arcs=[CreationCharacterArc(character="角色0", stage=f"阶段{index}",
                                                 change="从逃避到承担", cost="失去一段记忆")],
            faction_goals=[CreationFactionGoal(faction="势力0", goal="争夺灵脉井",
                                               obstruction="旧约限制", result="暂时控制")],
            must_events=["灵脉井异动"])
        for index in range(1, 4)
    ])


def test_allocation_volume_accepts_many_arcs_and_goals():
    volume = CreationVolumePlan(
        volume_number=3, title="第三卷", goal="收束灵脉旧案", main_conflict="多方争夺",
        climax="灵脉井公开暴走", ending_hook="旧约重启", pacing="多线收束",
        character_arcs=[CreationCharacterArc(character=f"角色{index}", stage="前中期",
                                             change="完成各自选择", cost="付出代价")
                        for index in range(30)],
        faction_goals=[CreationFactionGoal(faction=f"势力{index}", goal="争夺灵脉井",
                                           obstruction="旧约限制", result="暂时控制")
                       for index in range(12)],
        must_events=["灵脉井异动"])
    assert len(volume.character_arcs) == 30
    assert len(volume.faction_goals) == 12


def prepare_locked_plan(novel, monkeypatch):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    novel["client"].put(f"/api/v1/creation-plans/{plan['id']}/world-seed", json=SEED,
                        headers=novel["headers"]["writer"])
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: faction_drafts())
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/factions/tasks", json={},
        headers=novel["headers"]["writer"]).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: character_drafts())
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/characters/tasks", json={},
        headers=novel["headers"]["writer"]).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    factions = novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}/entities?kind=faction",
        headers=novel["headers"]["writer"]).json()["items"]
    characters = novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}/entities?kind=character",
        headers=novel["headers"]["writer"]).json()["items"]
    for entity in (factions[0], characters[0]):
        novel["client"].post(
            f"/api/v1/creation-plans/{plan['id']}/entities/{entity['id']}/lock",
            json={"locked": True}, headers=novel["headers"]["writer"])
    return plan


def test_creation_allocation_builds_volume_budgets(novel, monkeypatch):
    plan = prepare_locked_plan(novel, monkeypatch)
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: allocation_artifact())
    response = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/allocate/tasks",
        json={"total_word_count": 1_000_000, "volume_ratio": "343"},
        headers=novel["headers"]["writer"])
    assert response.status_code == 202, response.text
    job = response.json()
    result = asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    volumes = result["allocation"]["volumes"]
    assert [item["word_budget"] for item in volumes] == [300_000, 400_000, 300_000]
    assert [item["chapter_target"] for item in volumes] == [100, 133, 100]
    saved = novel["client"].get(f"/api/v1/creation-plans/{plan['id']}",
                                headers=novel["headers"]["writer"]).json()
    assert saved["stage"] == "allocate"
    assert len(saved["allocation"]["volumes"]) == 3


def test_creation_allocation_requires_locked_entities(novel, monkeypatch):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    novel["client"].put(f"/api/v1/creation-plans/{plan['id']}/world-seed", json=SEED,
                        headers=novel["headers"]["writer"])
    response = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/allocate/tasks", json={},
        headers=novel["headers"]["writer"])
    assert response.status_code == 409


def test_allocation_brief_maps_existing_contract():
    volume = allocation_artifact().volumes[0].model_dump(mode="json")
    volume.update({"target_word_min": 285_000, "target_word_max": 315_000})
    brief = allocation_brief(volume)
    assert brief["volume_number"] == 1
    assert len(brief["stages"]) == 3
    assert brief["stages"][0]["goal"] == "第1卷目标"
    assert brief["must_cast"][0]["name"] == "角色0"
    assert brief["faction_requirements"][0]["name"] == "势力0"
    assert brief["word_range"] == [285_000, 315_000]


def test_creation_volume_outline_uses_allocation_brief(novel, monkeypatch):
    plan = prepare_locked_plan(novel, monkeypatch)
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: allocation_artifact())
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/allocate/tasks",
        json={"total_word_count": 1_000_000, "volume_ratio": "343"},
        headers=novel["headers"]["writer"]).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    captured = {}

    async def fake_outline(project_id, payload, user, engine):
        captured["project_id"] = project_id
        captured["payload"] = payload
        return {"project_id": project_id, "outline_id": 99}

    monkeypatch.setattr(writing_api, "write_outline", fake_outline)
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/volumes/2/outline/tasks",
        json={"instruction": "节奏快一点"}, headers=novel["headers"]["writer"]).json()
    result = asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    assert result["outline_id"] == 99
    payload = captured["payload"]
    assert payload.volume_number == 2
    assert payload.brief["volume_number"] == 2
    assert payload.brief["stages"][0]["goal"] == "第2卷目标"
    assert payload.brief["must_cast"][0]["character_id"] > 0
    assert payload.target_word_min == 380_000
    assert payload.target_word_max == 420_000


def test_creation_volume_outline_saves_plan_brief(novel, monkeypatch):
    plan = prepare_locked_plan(novel, monkeypatch)
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: allocation_artifact())
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/allocate/tasks",
        json={"total_word_count": 1_000_000, "volume_ratio": "343"},
        headers=novel["headers"]["writer"]).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: creation_outline_artifact())
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/volumes/1/outline/tasks",
        json={}, headers=novel["headers"]["writer"]).json()
    result = asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    assert result["volume_ids"]
    with novel["engine"].connect() as connection:
        row = connection.execute(
            tables["novel_outline_volume"].select().where(
                tables["novel_outline_volume"].c.id == result["volume_ids"][0])).mappings().one()
    brief = row["plan_brief"]
    if isinstance(brief, str):
        brief = json.loads(brief)
    assert brief["volume_number"] == 1
    assert brief["stages"][0]["goal"] == "第1卷目标"
    assert row["target_word_min"] == 285_000
    assert row["target_word_max"] == 315_000


def test_creation_calibration_applies_future_volume_and_report(novel, monkeypatch):
    plan = prepare_locked_plan(novel, monkeypatch)
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: allocation_artifact())
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/allocate/tasks",
        json={"total_word_count": 1_000_000, "volume_ratio": "343"},
        headers=novel["headers"]["writer"]).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: creation_outline_artifact())
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/volumes/1/outline/tasks",
        json={}, headers=novel["headers"]["writer"]).json()
    outline = asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    volume_id = outline["volume_ids"][0]
    with novel["engine"].begin() as connection:
        for number in range(1, 6):
            connection.execute(tables["novel_chapter"].insert().values(
                project_id=novel["project"], volume_id=volume_id, chapter_number=number,
                title=f"第{number}章", summary="调查灵脉", actual_summary="主角调查灵脉并付出记忆代价",
                content="正文内容" * 500, word_count=2000, status="draft"))
    calibration = CreationCalibration(
        summary="前五章按计划推进，但第二卷目标需要更主动。",
        findings=[CreationCalibrationFinding(area="第一卷目标", planned="调查灵脉",
                                             actual="调查灵脉并付出记忆代价", verdict="on_track",
                                             suggestion="保持")],
        adjustments=[CreationCalibrationAdjustment(
            volume_number=2, reason="第二卷需要更主动的冲突",
            goal="主动争夺灵脉井", main_conflict="与旧势力正面冲突")],
        next_actions=["第二卷开篇直接进入争夺"])
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: calibration)
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/calibrate/tasks",
        json={"chapter_limit": 10}, headers=novel["headers"]["writer"]).json()
    result = asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    assert result["applied_volumes"] == [2]
    assert result["calibration"]["summary"].startswith("前五章")
    saved = novel["client"].get(f"/api/v1/creation-plans/{plan['id']}",
                                headers=novel["headers"]["writer"]).json()
    assert saved["allocation"]["volumes"][1]["goal"] == "主动争夺灵脉井"
    assert saved["allocation"]["calibration"]["findings"][0]["verdict"] == "on_track"


def test_creation_batch_outlines_creates_child_per_volume(novel, monkeypatch):
    plan = prepare_locked_plan(novel, monkeypatch)
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: allocation_artifact())
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/allocate/tasks",
        json={"total_word_count": 1_000_000, "volume_ratio": "343"},
        headers=novel["headers"]["writer"]).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    seen = []

    async def fake_outline(project_id, payload, user, engine):
        seen.append(payload.volume_number)
        return {"volume_number": payload.volume_number, "outline_id": payload.volume_number}

    monkeypatch.setattr(writing_api, "write_outline", fake_outline)
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/outlines/tasks", json={},
        headers=novel["headers"]["writer"]).json()
    result = asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    assert seen == [1, 2, 3]
    assert [item["volume_number"] for item in result["items"]] == [1, 2, 3]
    assert result["failed"] == []


def test_allocation_coverage_errors_reports_missing_and_unknown():
    artifact = allocation_artifact().model_dump(mode="json")
    errors = allocation_coverage_errors(artifact, ["势力0", "势力9"], ["角色0", "角色9"])
    assert any("势力9" in item for item in errors)
    assert any("角色9" in item for item in errors)
    assert allocation_coverage_errors(artifact, ["势力0"], ["角色0"]) == []
    unknown = allocation_artifact().model_dump(mode="json")
    unknown["volumes"][0]["character_arcs"][0]["character"] = "编造角色"
    errors = allocation_coverage_errors(unknown, ["势力0"], ["角色0"])
    assert any("编造角色" in item for item in errors)


def test_creation_allocation_fails_when_locked_entity_missing(novel, monkeypatch):
    plan = prepare_locked_plan(novel, monkeypatch)
    factions = novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}/entities?kind=faction",
        headers=novel["headers"]["writer"]).json()["items"]
    characters = novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}/entities?kind=character",
        headers=novel["headers"]["writer"]).json()["items"]
    for entity in (factions[1], characters[1]):
        novel["client"].post(
            f"/api/v1/creation-plans/{plan['id']}/entities/{entity['id']}/lock",
            json={"locked": True}, headers=novel["headers"]["writer"])
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: allocation_artifact())
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/allocate/tasks",
        json={"total_word_count": 1_000_000, "volume_ratio": "343"},
        headers=novel["headers"]["writer"]).json()
    with pytest.raises(Exception) as error:
        asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    assert "完整性校验" in str(error.value)


def test_creation_formal_profile_updates_after_draft_revision(novel, monkeypatch):
    plan = prepare_locked_plan(novel, monkeypatch)
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: allocation_artifact())
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/allocate/tasks",
        json={"total_word_count": 1_000_000, "volume_ratio": "343"},
        headers=novel["headers"]["writer"]).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))

    async def fake_outline(project_id, payload, user, engine):
        return {"volume_number": payload.volume_number}

    monkeypatch.setattr(writing_api, "write_outline", fake_outline)
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/volumes/1/outline/tasks",
        json={}, headers=novel["headers"]["writer"]).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    character = next(item for item in novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}/entities?kind=character",
        headers=novel["headers"]["writer"]).json()["items"]
        if item["name"] == "角色0")
    with novel["engine"].connect() as connection:
        formal = connection.execute(select(tables["novel_character"]).where(
            tables["novel_character"].c.project_id == novel["project"],
            tables["novel_character"].c.name == "角色0")).mappings().one()
    assert formal["motivation"] == character["draft"]["motivation"]
    novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/entities/{character['id']}/lock",
        json={"locked": False}, headers=novel["headers"]["writer"])
    changed = {**character["draft"], "motivation": "改成为旧城复仇"}
    novel["client"].put(
        f"/api/v1/creation-plans/{plan['id']}/entities/{character['id']}",
        json={"draft": changed}, headers=novel["headers"]["writer"])
    novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/entities/{character['id']}/lock",
        json={"locked": True}, headers=novel["headers"]["writer"])
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/volumes/2/outline/tasks",
        json={}, headers=novel["headers"]["writer"]).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    with novel["engine"].connect() as connection:
        updated = connection.execute(select(tables["novel_character"]).where(
            tables["novel_character"].c.project_id == novel["project"],
            tables["novel_character"].c.name == "角色0")).mappings().one()
    assert updated["motivation"] == "改成为旧城复仇"


def test_creation_outline_strict_gate_rejects_brief_miss(novel, monkeypatch):
    plan = prepare_locked_plan(novel, monkeypatch)
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: allocation_artifact())
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/allocate/tasks",
        json={"total_word_count": 1_000_000, "volume_ratio": "343"},
        headers=novel["headers"]["writer"]).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: single_volume_artifact())
    job = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/volumes/1/outline/tasks",
        json={}, headers=novel["headers"]["writer"]).json()
    with pytest.raises(Exception) as error:
        asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    assert "严格校验" in str(error.value)


def test_creation_seed_options_returns_three_to_four(novel, monkeypatch):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    options = CreationSeedOptionList(options=[
        "灵脉会回应人的执念\n每次借力都要偿还一段记忆\n灵脉一旦被唤醒就无法沉睡",
        "修行必须留下可见的代价\n境界越高越难隐藏欲望\n同一灵脉不能同时被两人继承",
        "超凡力量不能直接改变生死\n所有誓言都会留下回声\n越接近真相越容易被旧城记住",
    ])
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: options)
    response = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/world-seed/options",
        json={"field": "rules", "seed": {"core_concept": "灵脉旧城"}, "count": 3,
              "instruction": "规则要更冷峻"},
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert len(response.json()["options"]) == 3


def test_world_seed_creates_minimal_current_world_for_new_project(novel):
    project = novel["client"].post(
        "/api/v1/projects",
        json={"title": "新书", "genre": "仙侠", "setting": "待定", "tone": "自然",
              "target_length": "中长篇", "protagonist_goal": "待定"},
        headers=novel["headers"]["writer"]).json()
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{project['id']}",
        headers=novel["headers"]["writer"]).json()
    response = novel["client"].put(
        f"/api/v1/creation-plans/{plan['id']}/world-seed", json=SEED,
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    with novel["engine"].connect() as connection:
        world = connection.execute(select(tables["novel_world"]).where(
            tables["novel_world"].c.project_id == project["id"],
            tables["novel_world"].c.is_current.is_(True))).mappings().one()
    assert world["era"] == SEED["era"]
    assert SEED["rules"][0] in world["rules"]


def test_world_seed_draft_saves_partial_and_resumes(novel):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    response = novel["client"].put(
        f"/api/v1/creation-plans/{plan['id']}/world-seed/draft",
        json={"seed": {"core_concept": "旧城灵脉", "tone": "冷峻"}, "step": 2,
              "direction": "更克制"},
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    draft = response.json()["seed_draft"]
    assert draft["step"] == 2
    assert draft["seed"]["core_concept"] == "旧城灵脉"
    again = novel["client"].get(
        f"/api/v1/creation-plans/{plan['id']}",
        headers=novel["headers"]["writer"]).json()
    assert again["seed_draft"]["direction"] == "更克制"


def test_continuation_options_use_previous_volume(novel, monkeypatch):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    result = CreationContinuationOptionList(options=[
        CreationContinuationOption(title="旧债上门", premise="上一卷的停战约到期，债主带人上门。",
                                   bridge="接住停战约到期与旧债", hook="债主手里有主角父亲的旧印"),
        CreationContinuationOption(title="灵脉反噬", premise="灵脉井开始反噬，主角必须先救人再查真相。",
                                   bridge="接住灵脉井异动", hook="第一个倒下的是自己人"),
        CreationContinuationOption(title="身份暴露", premise="主角的秘密被公开，只能提前摊牌。",
                                   bridge="接住上一卷隐瞒的身份", hook="公开场合被迫选择立场"),
    ])
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: result)
    response = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/continuation/options", json={},
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    data = response.json()
    assert len(data["options"]) == 3
    assert data["previous"]["volume_number"] >= 1


def test_outline_list_filters_by_project(novel):
    second = novel["client"].post(
        "/api/v1/projects",
        json={"title": "另一本", "genre": "都市", "setting": "现代", "tone": "自然",
              "target_length": "短篇", "protagonist_goal": "生活"},
        headers=novel["headers"]["writer"]).json()
    for project_id, title, version in ((novel["project"], "第一本", 2), (second["id"], "第二本", 1)):
        response = novel["client"].post(
            "/api/v1/outlines",
            json={"project_id": project_id, "version_no": version, "summary": title,
                  "central_conflict": "冲突", "themes": "主题"},
            headers=novel["headers"]["writer"])
        assert response.status_code == 201, response.text
    page = novel["client"].get(
        f"/api/v1/outlines?project_id={novel['project']}",
        headers=novel["headers"]["writer"]).json()
    assert page["items"]
    assert all(item["project_id"] == novel["project"] for item in page["items"])


def test_creation_plan_saves_selected_template_refs(novel):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    response = novel["client"].put(
        f"/api/v1/creation-plans/{plan['id']}/template-refs",
        json={"character_ids": [11, 12], "plot_ids": [21]},
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert response.json()["template_refs"]["plot_ids"] == [21]


def test_world_seed_candidates_returns_three(novel, monkeypatch):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    def seed(text):
        return CreationWorldSeed(
            core_concept=text, era="旧城历", tone="冷峻", rules=["规则一", "规则二", "规则三"],
            power_system="灵脉", constraints=[], taboo="真名", hook="地下心跳",
            summary=f"{text}的世界规则与代价。")
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: CreationWorldSeedList(
        seeds=[seed("记忆旧城"), seed("灵脉王朝"), seed("无灵之地")]))
    response = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/world-seed/candidates",
        json={}, headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert len(response.json()["candidates"]) == 3


def test_faction_candidates_can_be_committed_selectively(novel, monkeypatch):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    novel["client"].put(f"/api/v1/creation-plans/{plan['id']}/world-seed",
                        json=SEED, headers=novel["headers"]["writer"])
    def make(name, goal):
        return CreationFactionDraft(name=name, goal=goal,
                                    resources="灵脉井",
                                    history="三百年前由旧城守夜人建立，靠灵脉井维持宗门运转，历代宗主都在旧约上签下名字，换取灵脉的庇护与资源。",
                                    hooks=["旧约到期"])
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: CreationFactionDraftList(
        factions=[make("候选宗门", "守住灵脉"), make("旧城议会", "控制灵脉井"), make("外环商盟", "垄断旧印")]))
    candidates = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/factions/candidates", json={},
        headers=novel["headers"]["writer"])
    assert candidates.status_code == 200, candidates.text
    items = candidates.json()["candidates"]
    assert items[0]["name"] == "候选宗门"
    committed = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/factions/commit",
        json={"factions": [items[0]]}, headers=novel["headers"]["writer"])
    assert committed.status_code == 200, committed.text
    assert any(item["name"] == "候选宗门" for item in committed.json()["items"])


def test_character_candidates_can_be_committed_selectively(novel, monkeypatch):
    plan = novel["client"].get(
        f"/api/v1/creation-plans/projects/{novel['project']}",
        headers=novel["headers"]["writer"]).json()
    novel["client"].put(f"/api/v1/creation-plans/{plan['id']}/world-seed", json=SEED,
                        headers=novel["headers"]["writer"])
    faction = faction_drafts().factions[0]
    novel["client"].post(f"/api/v1/creation-plans/{plan['id']}/factions/commit",
                         json={"factions": [faction.model_dump()]},
                         headers=novel["headers"]["writer"])
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: character_drafts())
    candidates = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/characters/candidates", json={},
        headers=novel["headers"]["writer"])
    assert candidates.status_code == 200, candidates.text
    items = candidates.json()["candidates"]
    assert items[0]["name"] == "角色0"
    committed = novel["client"].post(
        f"/api/v1/creation-plans/{plan['id']}/characters/commit",
        json={"characters": [items[0], items[1]]}, headers=novel["headers"]["writer"])
    assert committed.status_code == 200, committed.text
    names = {item["name"] for item in committed.json()["items"]}
    assert "角色0" in names and "角色1" in names


def test_character_appearance_validation():
    from api.creation_allocation import character_appearance_errors
    characters = [
        {"name": "主角", "locked": True, "draft": {"debut_volume": 1, "setup_volume": 0}},
        {"name": "后置角色", "locked": True, "draft": {"debut_volume": 3, "setup_volume": 2}},
        {"name": "未锁角色", "locked": False, "draft": {"debut_volume": 9}},
    ]
    assert character_appearance_errors(characters, 3) == []
    broken = [{"name": "越界角色", "locked": True, "draft": {"debut_volume": 4, "setup_volume": 5}}]
    errors = character_appearance_errors(broken, 3)
    assert any("超出" in error for error in errors)
    assert any("不早于" in error for error in errors)


def test_novel_stage_chat_returns_reply(novel, monkeypatch):
    seen = {}

    def generate(role, context, profile=None):
        seen.update(context)
        return CreationDiscussionReply(reply="先定力量代价：每次使用灵脉都会失去一段记忆。",
                                       questions=["代价由谁承担？"])

    monkeypatch.setattr(agents, "generate", generate)
    response = novel["client"].post(
        "/api/v1/novel-assistant/stage-chat",
        json={"stage": "world", "title": "星星点灯", "genre": "东方玄幻", "styles": "平实自然",
              "tags": ["升级流", "群像"], "audience": "male", "perspective": "first",
              "words": "300000", "ratio": "3223", "outline_mode": "strict",
              "outline_notes": "第一卷必须完成第一次大转折",
              "requirements": "主角必须还清师门债务",
              "selected_names": ["灵脉模板"], "selected_templates": [
                  {"name": "灵脉模板", "power_core": "灵脉以记忆为燃料", "costs": "失去记忆"}],
              "messages": [{"role": "user", "content": "先定力量代价"}]},
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert "灵脉" in response.json()["reply"]
    assert seen["tags"] == ["升级流", "群像"] and seen["audience"] == "male"
    assert seen["perspective"] == "first" and seen["requirements"] == "主角必须还清师门债务"
    assert seen["outline_mode"] == "strict" and seen["outline_notes"] == "第一卷必须完成第一次大转折"
    assert seen["selected_templates"][0]["costs"] == "失去记忆"
    assert "灵感来源" in agents.CREATION_STAGE_CHAT.task and "作品基础" in agents.CREATION_STAGE_CHAT.task
    assert "世界与大纲阶段" in agents.CREATION_STAGE_CHAT.task


def test_novel_stage_summary_returns_construction(novel, monkeypatch):
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: StageConstruction(
        summary="灵脉使用会失去记忆，势力围绕灵脉井形成脆弱停战。", key_points=["代价：失去记忆", "势力：三方牵制"]))
    response = novel["client"].post(
        "/api/v1/novel-assistant/stage-summary",
        json={"stage": "world", "title": "星星点灯", "genre": "东方玄幻", "styles": "平实自然",
              "selected_names": [], "messages": [{"role": "user", "content": "先定代价"}]},
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert "记忆" in response.json()["summary"]


def test_character_roster_uses_selected_templates_and_count(novel, monkeypatch):
    seen = {}
    characters = [CreationRosterCharacter(
        name=name, role="角色", template_source=source, identity="身份",
        motivation="动机", conflict="冲突", arc="弧线", traits=["冷静"]) for name, source in
        (("沈砚", "角色模板甲"), ("顾晚", "角色模板乙"))]

    def generate(role, context, profile=None):
        seen.update(context)
        return CreationCharacterRoster(characters=characters,
                                       factions=[CreationRosterFaction(
                                           name="灯楼", template_source="势力模板甲", goal="收灯税")],
                                       summary="一组相互制衡的角色与势力。",
                                       key_points=["主角候选：沈砚", "配角：顾晚"])

    monkeypatch.setattr(agents, "generate", generate)
    response = novel["client"].post(
        "/api/v1/novel-assistant/character-roster",
        json={"stage": "character", "title": "归墟灯", "genre": "东方玄幻", "styles": "冷峻克制",
              "selected_names": ["角色模板甲", "角色模板乙"],
              "selected_templates": [{"name": "角色模板甲"}, {"name": "角色模板乙"}],
              "faction_names": ["势力模板甲"], "faction_templates": [{"name": "势力模板甲"}],
              "messages": [{"role": "user", "content": "请生成角色图鉴"}]},
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert seen["count"] == 2
    assert seen["faction_count"] == 1
    assert seen["faction_names"] == ["势力模板甲"]
    assert [item["name"] for item in seen["selected_templates"]] == ["角色模板甲", "角色模板乙"]
    assert len(response.json()["characters"]) == 2
    assert response.json()["factions"][0]["name"] == "灯楼"
    assert response.json()["summary"] == "一组相互制衡的角色与势力。"


def test_outline_flow_receives_protagonist_and_roster(novel, monkeypatch):
    seen = {}
    flow = CreationOutlineFlow(
        start=CreationFlowNode(title="开局", summary="主角接下师门债。"),
        end=CreationFlowNode(title="结局", summary="主角还清债务并找回妹妹。"),
        volumes=[CreationFlowNode(title="第一卷", summary="立债", children=[
            CreationFlowNode(title="初入灯坊", summary="主角发现灯债账目", characters=["沈砚", "顾晚"])])],
        paths=[CreationFlowCharacterPath(name="沈砚", presence="全程", volumes=["第一卷"]),
               CreationFlowCharacterPath(name="顾晚", presence="阶段", volumes=["第一卷"])],
        summary="归墟灯世界与还债寻妹主线。", key_points=["开篇立债", "结尾清算"])

    def generate(role, context, profile=None):
        seen.update(context)
        return flow

    monkeypatch.setattr(agents, "generate", generate)
    response = novel["client"].post(
        "/api/v1/novel-assistant/outline-flow",
        json={"stage": "world", "title": "归墟灯", "genre": "东方玄幻",
              "ratio": "343",
              "selected_names": ["剑来"],
              "selected_templates": [{"name": "剑来"}],
              "plot_names": ["完整剧情模板"], "plot_templates": [{"name": "完整剧情模板"}],
              "protagonist": {"name": "沈砚", "motivation": "还债"},
              "characters": [{"name": "沈砚"}, {"name": "顾晚"}],
              "factions": [{"name": "灯楼"}, {"name": "守灯司"}],
              "start": "师门负债", "end": "还清债务",
              "messages": [{"role": "user", "content": "生成大纲"}]},
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert seen["protagonist"]["name"] == "沈砚"
    assert [item["name"] for item in seen["characters"]] == ["沈砚", "顾晚"]
    assert [item["name"] for item in seen["factions"]] == ["灯楼", "守灯司"]
    assert seen["plot_names"] == ["完整剧情模板"]
    assert seen["volume_count"] == 3
    assert seen["plot_templates"][0]["name"] == "完整剧情模板"
    assert seen["start"] == "师门负债" and seen["end"] == "还清债务"
    assert response.json()["volumes"][0]["children"][0]["title"] == "初入灯坊"

    missing = novel["client"].post(
        "/api/v1/novel-assistant/outline-flow",
        json={"stage": "world", "characters": [{"name": "顾晚"}],
              "messages": [{"role": "user", "content": "生成大纲"}]},
        headers=novel["headers"]["writer"])
    assert missing.status_code == 422
    no_plot_templates = novel["client"].post(
        "/api/v1/novel-assistant/outline-flow",
        json={"stage": "world", "selected_names": ["剑来"], "selected_templates": [{"name": "剑来"}],
              "protagonist": {"name": "沈砚"}, "characters": [{"name": "沈砚"}],
              "messages": [{"role": "user", "content": "生成大纲"}]},
        headers=novel["headers"]["writer"])
    assert no_plot_templates.status_code == 422


DRAFT_PAYLOAD = {
    "draft": {"title": "星星点灯", "genre": "东方玄幻", "styles": "平实自然",
              "tags": ["升级流", "群像"], "audience": "male", "perspective": "first",
              "words": "300000", "ratio": "3223", "requirements": "主角要还债",
              "outline_notes": "第一卷完成第一次大转折", "outline_mode": "strict"},
    "stage": 3,
    "completed_stages": [1, 2],
    "selected": {"world_ids": [11], "character_ids": [21, 22], "plot_ids": [31]},
    "chats": {"world": [{"role": "assistant", "content": "选项1：规则优先"},
                        {"role": "user", "content": "选 1"}],
              "character": [], "plot": []},
    "summaries": {"world": {"summary": "灵脉以记忆为代价，势力围绕灵脉井形成停战。",
                            "key_points": ["代价：失去记忆", "势力：三方牵制"]},
                  "character": None, "plot": None},
    "chat_input": "还在输入的追问",
}


def test_novel_draft_can_be_saved_listed_resumed_and_deleted(novel):
    headers = novel["headers"]["writer"]
    created = novel["client"].post("/api/v1/novel-assistant/drafts", json=DRAFT_PAYLOAD, headers=headers)
    assert created.status_code == 201, created.text
    item = created.json()["item"]
    assert item["title"] == "星星点灯"
    assert item["stage"] == 3
    assert item["flow_version"] == 1

    listed = novel["client"].get("/api/v1/novel-assistant/drafts", headers=headers)
    assert listed.status_code == 200, listed.text
    assert [row["id"] for row in listed.json()["items"]] == [item["id"]]

    detail = novel["client"].get(f"/api/v1/novel-assistant/drafts/{item['id']}", headers=headers)
    assert detail.status_code == 200, detail.text
    payload = detail.json()["item"]["payload"]
    assert payload["draft"]["perspective"] == "first"
    assert payload["draft"]["outline_mode"] == "strict"
    assert payload["completed_stages"] == [1, 2]
    assert payload["chats"]["world"][1]["content"] == "选 1"
    assert payload["summaries"]["world"]["key_points"] == ["代价：失去记忆", "势力：三方牵制"]
    assert payload["selected"]["character_ids"] == [21, 22]
    assert payload["chat_input"] == "还在输入的追问"

    updated_payload = {**DRAFT_PAYLOAD, "stage": 5, "flow_version": 3,
                       "summaries": {**DRAFT_PAYLOAD["summaries"],
                                     "plot": {"summary": "每卷用不可逆的代价升级冲突。", "key_points": ["卷末钩子"]}}}
    updated = novel["client"].put(f"/api/v1/novel-assistant/drafts/{item['id']}",
                                  json=updated_payload, headers=headers)
    assert updated.status_code == 200, updated.text
    assert updated.json()["item"]["stage"] == 5
    assert updated.json()["item"]["flow_version"] == 3

    removed = novel["client"].delete(f"/api/v1/novel-assistant/drafts/{item['id']}", headers=headers)
    assert removed.status_code == 204, removed.text
    missing = novel["client"].get(f"/api/v1/novel-assistant/drafts/{item['id']}", headers=headers)
    assert missing.status_code == 404


def test_novel_drafts_are_private_to_their_account(novel):
    headers = novel["headers"]["writer"]
    created = novel["client"].post("/api/v1/novel-assistant/drafts", json=DRAFT_PAYLOAD, headers=headers)
    draft_id = created.json()["item"]["id"]
    other = novel["headers"]["other"]
    assert novel["client"].get("/api/v1/novel-assistant/drafts", headers=other).json()["items"] == []
    assert novel["client"].get(f"/api/v1/novel-assistant/drafts/{draft_id}", headers=other).status_code == 404
    assert novel["client"].put(f"/api/v1/novel-assistant/drafts/{draft_id}",
                               json=DRAFT_PAYLOAD, headers=other).status_code == 404
    assert novel["client"].delete(f"/api/v1/novel-assistant/drafts/{draft_id}", headers=other).status_code == 404
    assert novel["client"].get(f"/api/v1/novel-assistant/drafts/{draft_id}", headers=headers).status_code == 200


def test_novel_draft_validates_stage_and_unknown_fields(novel):
    headers = novel["headers"]["writer"]
    invalid_stage = {**DRAFT_PAYLOAD, "stage": 6}
    assert novel["client"].post("/api/v1/novel-assistant/drafts", json=invalid_stage,
                                headers=headers).status_code == 422
    unknown = {**DRAFT_PAYLOAD, "surprise": True}
    assert novel["client"].post("/api/v1/novel-assistant/drafts", json=unknown,
                                headers=headers).status_code == 422
    # 基础信息可以留空：任何阶段都能保存。
    empty = novel["client"].post("/api/v1/novel-assistant/drafts",
                                 json={"stage": 1}, headers=headers)
    assert empty.status_code == 201, empty.text
