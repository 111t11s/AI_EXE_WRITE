import asyncio

import pytest

from agents import writing_agents as agents
from api import generation_jobs

from api.writing_schemas import CreationWorldSeed
from test_character_generation import novel  # noqa: F401 - pytest fixture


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
