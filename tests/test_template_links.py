"""角色模板与势力模板的关联同步，以及缺失势力自动创建。"""

from agents import writing_agents as agents
from api.writing_schemas import (CharacterTemplateDraft, FactionTemplateChatReply,
                                 FactionTemplateDraft)
from test_character_generation import novel  # noqa: F401 - pytest fixture


def _wait_job(client, headers, job_id):
    events = client.get(f"/api/v1/generation-jobs/{job_id}/events", headers=headers)
    assert "event: result" in events.text and "event: error" not in events.text, events.text
    return client.get(f"/api/v1/generation-jobs/{job_id}", headers=headers).json()


def test_template_prompts_include_link_fields():
    assert "factions" in agents.CHARACTER_TEMPLATE_ANALYST.task
    assert "factions" in agents.CHARACTER_TEMPLATE_CHAT.task
    assert "members" in agents.FACTION_TEMPLATE_CHAT.task


def test_character_factions_sync_with_existing_and_auto_create(novel, monkeypatch):
    headers = novel["headers"]["writer"]
    client = novel["client"]
    existing = FactionTemplateDraft(
        name="萧家", source="斗破苍穹", faction_type="家族", summary="萧族势力。", members=[]).model_dump()
    saved = client.post("/api/v1/faction-templates", json={"templates": [existing]}, headers=headers)
    assert saved.status_code == 200, saved.text
    seen = {}

    def fake(role, context, profile=None):
        assert role is agents.FACTION_TEMPLATE_CHAT
        seen.update(context)
        return FactionTemplateChatReply(
            reply="已整理势力结构。",
            template=FactionTemplateDraft(name=context["name"], source=context["source"],
                                          faction_type="宗门", summary="自动创建的势力。", members=[]))

    monkeypatch.setattr(agents, "generate", fake)
    character = CharacterTemplateDraft(
        name="萧炎", source="斗破苍穹", category="主角", summary="萧家后辈。",
        factions=["萧家", "云岚宗"]).model_dump()
    saved = client.post("/api/v1/character-templates", json={"templates": [character]}, headers=headers)
    assert saved.status_code == 200, saved.text
    item = saved.json()["items"][0]
    assert item["factions"] == ["萧家", "云岚宗"]
    assert "散人" not in item["tags"]
    factions = client.get("/api/v1/faction-templates", headers=headers).json()["items"]
    assert next(row for row in factions if row["name"] == "萧家")["members"] == ["萧炎"]

    tasks = client.get("/api/v1/generation-jobs?category=templates", headers=headers).json()
    auto = next(row for row in tasks["items"] if row["kind"] == "faction_template")
    assert "云岚宗" in auto["title"]
    job = _wait_job(client, headers, auto["id"])
    assert job["status"] == "completed"
    assert seen["name"] == "云岚宗" and seen["source"] == "斗破苍穹"
    assert job["result"]["template"]["members"] == ["萧炎"]
    factions = client.get("/api/v1/faction-templates", headers=headers).json()["items"]
    assert next(row for row in factions if row["name"] == "云岚宗")["members"] == ["萧炎"]
    listed = client.get("/api/v1/character-templates", headers=headers).json()["items"]
    assert next(row for row in listed if row["name"] == "萧炎")["factions"] == ["萧家", "云岚宗"]


def test_factionless_tag_and_two_way_sync(novel):
    headers = novel["headers"]["writer"]
    client = novel["client"]
    lonely = CharacterTemplateDraft(
        name="纳兰嫣然", source="斗破苍穹", summary="云岚宗弟子。", factions=[]).model_dump()
    saved = client.post("/api/v1/character-templates", json={"templates": [lonely]}, headers=headers)
    assert saved.status_code == 200, saved.text
    item = saved.json()["items"][0]
    assert item["factions"] == [] and "散人" in item["tags"]

    faction = FactionTemplateDraft(
        name="云岚宗", source="斗破苍穹", faction_type="宗门", summary="云岚宗势力。",
        members=["纳兰嫣然", "云韵"]).model_dump()
    saved = client.post("/api/v1/faction-templates", json={"templates": [faction]}, headers=headers)
    assert saved.status_code == 200, saved.text
    assert next(row for row in saved.json()["items"] if row["name"] == "云岚宗")["members"] == ["纳兰嫣然", "云韵"]
    char = next(row for row in client.get("/api/v1/character-templates", headers=headers).json()["items"]
                if row["name"] == "纳兰嫣然")
    assert char["factions"] == ["云岚宗"]
    assert "散人" not in char["tags"]

    member = CharacterTemplateDraft(
        name="云韵", source="斗破苍穹", summary="云岚宗宗主。", factions=["云岚宗"]).model_dump()
    saved = client.post("/api/v1/character-templates", json={"templates": [member]}, headers=headers)
    assert saved.status_code == 200, saved.text
    item = next(row for row in saved.json()["items"] if row["name"] == "云韵")
    assert item["factions"] == ["云岚宗"]
    faction_row = next(row for row in client.get("/api/v1/faction-templates", headers=headers).json()["items"]
                       if row["name"] == "云岚宗")
    assert faction_row["members"] == ["纳兰嫣然", "云韵"]

    # 角色改为无势力：从势力成员中移除并重新获得「散人」标签。
    updated = client.put(f"/api/v1/character-templates/{item['id']}", json={
        "name": "云韵", "source": "斗破苍穹", "summary": "云岚宗宗主。", "factions": []}, headers=headers)
    assert updated.status_code == 200, updated.text
    assert updated.json()["item"]["factions"] == [] and "散人" in updated.json()["item"]["tags"]
    faction_row = next(row for row in client.get("/api/v1/faction-templates", headers=headers).json()["items"]
                       if row["name"] == "云岚宗")
    assert faction_row["members"] == ["纳兰嫣然"]

    # 删除势力：同作品角色的势力栏里也移除该势力，无势力角色自动带「散人」。
    removed = client.delete(f"/api/v1/faction-templates/{faction_row['id']}", headers=headers)
    assert removed.status_code == 204
    char = next(row for row in client.get("/api/v1/character-templates", headers=headers).json()["items"]
                if row["name"] == "纳兰嫣然")
    assert char["factions"] == [] and "散人" in char["tags"]
