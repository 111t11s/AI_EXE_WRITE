"""P0：世界观与第一卷大纲拆成两个产物。

世界观阶段只保存项目、世界观、势力和男女主；大纲由独立的写作任务生成。
"""

import asyncio
from contextlib import asynccontextmanager

import pytest
from pydantic import ValidationError

from agents import worldbuilding_agent as agent
from db.models import WorldBlueprint


BLUEPRINT = {
    "project": {
        "title": "潮汐地图", "genre": "玄幻", "setting": "被潮水淹没的旧城",
        "tone": "冷硬", "target_length": "长篇", "protagonist_goal": "找回失落的岸线",
    },
    "world": {
        "summary": "街道随潮水移动的城市", "era": "洪水之后",
        "history": "洪水埋掉了所有地标", "rules": "地图只在退潮时有效",
        "template": {"core_concept": "这是一个潮汐城市的世界", "genre": "玄幻"},
    },
    "factions": [{"name": "潮汐议会", "summary": "控制潮汐码头"}],
    "power_system": {"name": "潮汐术", "source": "潮水"},
}


def test_world_blueprint_rejects_outline_field():
    """世界观解析不再接受 outline；多返回大纲会被 Schema 拒绝，避免又写进世界观阶段。"""
    payload = {**BLUEPRINT, "outline": {"summary": "第一卷", "central_conflict": "冲突"}}
    with pytest.raises(ValidationError):
        WorldBlueprint.model_validate(payload)


def test_world_blueprint_content_issues_do_not_require_outline():
    blueprint = WorldBlueprint.model_validate(BLUEPRINT)
    assert agent._blueprint_content_issues(blueprint) == []


def test_save_world_persists_world_and_leads_without_outline(monkeypatch):
    calls = []

    async def fake_tool(session, name, arguments):
        calls.append((name, arguments))
        if name == "create_novel_project":
            return {"id": 10}
        if name == "create_novel_world":
            return {"id": 20}
        if name == "create_novel_faction":
            return {"id": 40}
        if name == "generate_novel_core_characters":
            return {"character_ids": [7, 8], "counts": {"protagonist": 2}}
        raise AssertionError(f"世界观阶段不应调用 {name}")

    @asynccontextmanager
    async def fake_session():
        yield object()

    monkeypatch.setattr(agent, "call_world_tool", fake_tool)
    monkeypatch.setattr(agent, "worldbuilding_session", fake_session)
    state = agent.ConversationState(account_id=1, values={})
    blueprint = WorldBlueprint.model_validate(BLUEPRINT)

    asyncio.run(agent.WorldbuildingAssistant.save_world(state, blueprint, None))

    assert [name for name, _ in calls] == [
        "create_novel_project", "create_novel_world", "create_novel_faction",
        "generate_novel_core_characters",
    ]
    assert state.project_id == 10 and state.world_id == 20
    assert state.character_ids == [7, 8]
    assert state.outline_id is None and state.first_volume_id is None
    assert state.persistence_error is None
