"""新建小说：五阶段构造与草稿在一次创建中原子落库。"""

from agents import writing_agents as agents
from api.writing_schemas import (
    CreationLifecycleAssignment, CreationLifecyclePlan,
)
from test_character_generation import novel  # noqa: F401 - pytest fixture


def test_wizard_create_persists_constructs_and_deletes_draft(novel):
    client = novel["client"]
    headers = novel["headers"]["writer"]
    draft = client.post(
        "/api/v1/novel-assistant/drafts",
        json={
            "draft": {
                "title": "构造之书", "genre": "仙侠", "styles": "冷峻克制",
                "character_mode": "dual", "outline_mode": "strict",
                "outline_notes": "第一卷末揭开师父失踪真相",
            },
            "stage": 5,
            "completed_stages": [1, 2, 3, 4, 5],
        },
        headers=headers)
    assert draft.status_code == 201, draft.text
    draft_id = draft.json()["item"]["id"]
    saved = client.get(f"/api/v1/novel-assistant/drafts/{draft_id}", headers=headers)
    assert saved.json()["item"]["payload"]["draft"]["character_mode"] == "dual"

    world_summary = "归墟世界的力量随潮汐涨落，渡海者用记忆换取航路。"
    response = client.post(
        "/api/v1/novel-assistant/new-novel/projects",
        json={
            "project": {
                "title": "构造之书", "genre": "仙侠", "setting": "归墟旧城",
                "tone": "冷峻克制", "target_length": "中篇", "target_word_count": 300000,
                "volume_ratio": "343", "premise": "主角寻找失踪的师父",
                "protagonist_goal": "查清归墟航路的代价", "protagonist_mode": "dual",
            },
            "template_refs": {"world_ids": [], "character_ids": [], "plot_ids": []},
            "stage_constructs": {
                "world": {
                    "summary": world_summary,
                    "key_points": ["涨潮才能修行", "航行会失去记忆", "归墟眼禁止运功"],
                },
                "faction": {
                    "summary": "灯楼与守灯司围绕灯税与旧约互相牵制。",
                    "key_points": ["灯楼掌握旧约", "守灯司收取灯税"],
                },
                "character": {
                    "summary": "双主角立场相反，一个记得旧事，一个被剪裁记忆。",
                    "key_points": ["男主负责追查", "女主负责执行"],
                },
                "plot": {
                    "summary": "每卷用一次不可逆代价升级冲突。",
                    "key_points": ["第一卷失去航标", "第二卷失去同伴"],
                },
                "outline_mode": "strict",
                "outline_notes": "第一卷末揭开师父失踪真相",
                "perspective": "first",
                "audience": "male",
                "character_mode": "dual",
            },
            "draft_id": draft_id,
        },
        headers=headers)
    assert response.status_code == 201, response.text
    body = response.json()
    project_id = body["project"]["id"]
    assert body["project"]["protagonist_mode"] == "dual"
    plan = body["plan"]
    assert plan["project_id"] == project_id
    assert plan["stage_constructs"] == {
        "world": {"summary": world_summary, "key_points": ["涨潮才能修行", "航行会失去记忆", "归墟眼禁止运功"]},
        "faction": {"summary": "灯楼与守灯司围绕灯税与旧约互相牵制。",
                    "key_points": ["灯楼掌握旧约", "守灯司收取灯税"]},
        "character": {"summary": "双主角立场相反，一个记得旧事，一个被剪裁记忆。",
                      "key_points": ["男主负责追查", "女主负责执行"]},
        "plot": {"summary": "每卷用一次不可逆代价升级冲突。",
                 "key_points": ["第一卷失去航标", "第二卷失去同伴"]},
        "outline_mode": "strict",
        "outline_notes": "第一卷末揭开师父失踪真相",
        "perspective": "first",
        "audience": "male",
        "character_mode": "dual",
        "plot_skeleton": None,
        "factions": [],
        "characters": [],
        "lifecycle_plan": None,
    }
    fetched = client.get(
        f"/api/v1/creation-plans/projects/{project_id}", headers=headers)
    assert fetched.status_code == 200 and fetched.json()["stage_constructs"] == plan["stage_constructs"]
    assert client.get(f"/api/v1/novel-assistant/drafts/{draft_id}", headers=headers).status_code == 404
    drafts = client.get("/api/v1/novel-assistant/drafts", headers=headers).json()["items"]
    assert all(item["id"] != draft_id for item in drafts)


def test_wizard_create_requires_owned_fields_and_keeps_draft_on_validation_error(novel):
    client = novel["client"]
    headers = novel["headers"]["writer"]
    draft = client.post(
        "/api/v1/novel-assistant/drafts",
        json={"draft": {"title": "保留草稿", "genre": "仙侠", "styles": "冷峻", "character_mode": "single"}},
        headers=headers)
    draft_id = draft.json()["item"]["id"]
    response = client.post(
        "/api/v1/novel-assistant/new-novel/projects",
        json={
            "project": {
                "title": "保留草稿", "genre": "仙侠", "setting": "旧城", "tone": "冷峻",
                "target_length": "中篇", "protagonist_goal": "目标",
            },
            "stage_constructs": {"character_mode": "invalid-mode"},
            "draft_id": draft_id,
        },
        headers=headers)
    assert response.status_code == 422
    assert client.get(f"/api/v1/novel-assistant/drafts/{draft_id}", headers=headers).status_code == 200


def test_lifecycle_plan_endpoint_returns_faction_and_character_lifecycles(novel, monkeypatch):
    headers = novel["headers"]["writer"]
    plan = CreationLifecyclePlan(
        factions=[CreationLifecycleAssignment(
            name="青灵盟", lifecycle_stage="贯穿全文", active_nodes=["前期节点"],
            function="提供主角团归属", first_node="前期节点", last_node="后期节点")],
        characters=[CreationLifecycleAssignment(
            name="主角", lifecycle_stage="贯穿全文", active_nodes=["前期节点"],
            function="推动主线", first_node="前期节点", last_node="后期节点")],
        summary="势力与角色贯穿全书。",
    )
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: plan)
    response = novel["client"].post(
        "/api/v1/novel-assistant/lifecycle-plan",
        json={
            "title": "生命周期测试", "genre": "玄幻",
            "plot_skeleton": {"phases": [{"phase": "前期", "nodes": [{"id": "n1", "title": "前期节点"}]}]},
            "factions": [{"name": "青灵盟"}],
            "characters": [{"name": "主角"}],
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["factions"][0]["lifecycle_stage"] == "贯穿全文"
    assert data["characters"][0]["name"] == "主角"
