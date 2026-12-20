"""势力立场（5 档）与行事方式（守序/务实/混乱）的校验、保存与落库。"""

import asyncio

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from agents import writing_agents as agents
from api import generation_jobs
from api.novel_tables import tables
from api.writing_schemas import (CreationCharacterRoster, CreationFactionDraft,
                                 CreationFactionDraftList, CreationRosterCharacter,
                                 CreationRosterFaction, FactionTemplateDraft)
from test_character_generation import novel  # noqa: F401 - pytest fixture


def test_faction_schema_rejects_unknown_alignment_and_behavior():
    with pytest.raises(ValidationError):
        FactionTemplateDraft(name="错误势力", alignment="混乱正义")
    with pytest.raises(ValidationError):
        FactionTemplateDraft(name="错误势力", behavior="随性")
    draft = FactionTemplateDraft(name="正确势力", alignment="结果正义", behavior="务实")
    assert draft.alignment == "结果正义" and draft.behavior == "务实"
    assert FactionTemplateDraft(name="旧数据").alignment == ""


def test_faction_alignment_persists_through_crud(novel):
    client, headers = novel["client"], novel["headers"]["writer"]
    created = client.post("/api/v1/factions", headers=headers, json={
        "world_id": novel["world"], "name": "审判庭", "faction_type": "组织",
        "alignment": "结果正义", "behavior": "务实", "summary": "为最终胜利可接纳黑暗手段。"})
    assert created.status_code == 201, created.text
    row = created.json()
    assert row["alignment"] == "结果正义" and row["behavior"] == "务实"
    fetched = client.get(f"/api/v1/factions/{row['id']}", headers=headers).json()
    assert fetched["alignment"] == "结果正义" and fetched["behavior"] == "务实"
    invalid = client.post("/api/v1/factions", headers=headers, json={
        "world_id": novel["world"], "name": "错误势力", "summary": "x", "alignment": "混乱正义"})
    assert invalid.status_code == 422


def test_faction_template_saves_alignment_and_behavior(novel):
    client, headers = novel["client"], novel["headers"]["writer"]
    saved = client.post("/api/v1/faction-templates", headers=headers, json={"templates": [{
        "name": "青云宗", "source": "测试书", "genre": "仙侠", "faction_type": "宗门",
        "alignment": "绝对正义", "behavior": "守序", "summary": "以旧约为纲的名门正派。"}]})
    assert saved.status_code == 200, saved.text
    item = next(row for row in saved.json()["items"] if row["name"] == "青云宗")
    assert item["alignment"] == "绝对正义" and item["behavior"] == "守序"
    listed = client.get("/api/v1/faction-templates?query=绝对正义", headers=headers).json()["items"]
    assert any(row["name"] == "青云宗" for row in listed)
    invalid = client.post("/api/v1/faction-templates", headers=headers, json={"templates": [{
        "name": "错误势力", "alignment": "混乱正义"}]})
    assert invalid.status_code == 422


def test_character_roster_returns_faction_alignment(novel, monkeypatch):
    roster = CreationCharacterRoster(
        characters=[CreationRosterCharacter(
            name="沈砚", role="主角", template_source="原创", identity="守灯人",
            motivation="收齐灯税", conflict="与旧约冲突", arc="从守约到破约")],
        factions=[CreationRosterFaction(
            name="灯楼", template_source="原创", alignment="利己之恶", behavior="守序",
            goal="收灯税")],
        summary="围绕灯税与旧约的势力格局。", key_points=["势力立场对立"])
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: roster)
    response = novel["client"].post(
        "/api/v1/novel-assistant/character-roster",
        json={"stage": "character", "title": "归墟灯", "genre": "东方玄幻",
              "messages": [{"role": "user", "content": "生成角色图鉴"}]},
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    faction = response.json()["factions"][0]
    assert faction["alignment"] == "利己之恶" and faction["behavior"] == "守序"


def test_creation_faction_alignment_writes_to_formal_faction(novel, monkeypatch):
    from api import novel_writing_api as writing_api
    from test_creation_plans import (SEED, allocation_artifact, character_drafts,
                                     faction_drafts)

    client, headers = novel["client"], novel["headers"]["writer"]
    plan = client.get(f"/api/v1/creation-plans/projects/{novel['project']}",
                      headers=headers).json()
    assert client.put(f"/api/v1/creation-plans/{plan['id']}/world-seed", json=SEED,
                      headers=headers).status_code == 200
    drafts = faction_drafts()
    drafts.factions[0] = drafts.factions[0].model_copy(
        update={"alignment": "利己之恶", "behavior": "守序"})
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: drafts)
    job = client.post(f"/api/v1/creation-plans/{plan['id']}/factions/tasks", json={},
                      headers=headers).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: character_drafts())
    job = client.post(f"/api/v1/creation-plans/{plan['id']}/characters/tasks", json={},
                      headers=headers).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    factions = client.get(f"/api/v1/creation-plans/{plan['id']}/entities?kind=faction",
                          headers=headers).json()["items"]
    characters = client.get(f"/api/v1/creation-plans/{plan['id']}/entities?kind=character",
                            headers=headers).json()["items"]
    assert factions[0]["draft"]["alignment"] == "利己之恶"
    assert factions[0]["draft"]["behavior"] == "守序"
    for entity in (factions[0], characters[0]):
        assert client.post(
            f"/api/v1/creation-plans/{plan['id']}/entities/{entity['id']}/lock",
            json={"locked": True}, headers=headers).status_code == 200
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: allocation_artifact())
    job = client.post(f"/api/v1/creation-plans/{plan['id']}/allocate/tasks",
                      json={"total_word_count": 1_000_000, "volume_ratio": "343"},
                      headers=headers).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))

    async def fake_outline(project_id, payload, user, engine):
        return {"volume_number": payload.volume_number}

    monkeypatch.setattr(writing_api, "write_outline", fake_outline)
    job = client.post(f"/api/v1/creation-plans/{plan['id']}/volumes/1/outline/tasks",
                      json={}, headers=headers).json()
    asyncio.run(generation_jobs.store.wait(generation_jobs.store.jobs[job["id"]]))
    with novel["engine"].connect() as connection:
        formal = connection.execute(select(tables["novel_faction"]).where(
            tables["novel_faction"].c.world_id == novel["world"],
            tables["novel_faction"].c.name == "势力0")).mappings().one()
    assert formal["alignment"] == "利己之恶" and formal["behavior"] == "守序"
