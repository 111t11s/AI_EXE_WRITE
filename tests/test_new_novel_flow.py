"""新建小说：五阶段构造与草稿在一次创建中原子落库。"""

from agents import writing_agents as agents
from api.writing_schemas import (
    CreationCastNodeNeed, CreationCastPlan, CreationCastTemplateChoice,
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


def test_cast_plan_endpoint_selects_templates_and_node_needs(novel, monkeypatch):
    headers = novel["headers"]["writer"]
    skeleton = {
        "phases": [
            {"phase": "前期", "nodes": [{"title": "前期节点"}]},
            {"phase": "中期", "nodes": [{"title": "中期节点"}]},
            {"phase": "后期", "nodes": [{"title": "后期节点"}]},
        ],
    }
    plan = CreationCastPlan(
        faction_templates=[CreationCastTemplateChoice(
            name="青灵盟", source="《测试势力》", reason="主角归属")],
        character_templates=[CreationCastTemplateChoice(
            name="主角", source="《测试角色》", reason="可作主角候选")],
        nodes=[
            CreationCastNodeNeed(
                phase="前期", node_title="前期节点", faction_count=1, character_count=1,
                expected_faction_templates=["青灵盟"], expected_character_templates=["主角"],
                reason="开局需要归属与主角"),
            CreationCastNodeNeed(
                phase="中期", node_title="中期节点", faction_count=1, character_count=1,
                expected_faction_templates=["青灵盟"], expected_character_templates=["主角"],
                reason="中期需要同一势力推动"),
            CreationCastNodeNeed(
                phase="后期", node_title="后期节点", faction_count=1, character_count=1,
                expected_faction_templates=["青灵盟"], expected_character_templates=["主角"],
                reason="后期回收"),
        ],
        summary="AI 选角。", key_points=["主角贯穿"],
    )
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: plan)
    response = novel["client"].post(
        "/api/v1/novel-assistant/cast-plan",
        json={
            "title": "AI 选角测试", "genre": "玄幻",
            "plot_skeleton": skeleton,
            "faction_options": [{"name": "青灵盟", "source": "《测试势力》", "summary": "势力"}],
            "character_options": [{"name": "主角", "source": "《测试角色》", "summary": "角色",
                                   "lead_candidate": True}],
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["faction_templates"][0]["name"] == "青灵盟"
    assert data["character_templates"][0]["name"] == "主角"
    assert [node["node_title"] for node in data["nodes"]] == ["前期节点", "中期节点", "后期节点"]


def test_cast_plan_is_persisted_in_novel_draft(novel):
    headers = novel["headers"]["writer"]
    created = novel["client"].post(
        "/api/v1/novel-assistant/drafts",
        json={
            "flow_version": 5, "stage": 2,
            "draft": {"title": "选角草稿", "genre": "玄幻", "styles": "平实自然"},
            "cast_plan": {
                "faction_templates": [{"name": "青灵盟"}],
                "character_templates": [{"name": "主角"}],
                "nodes": [{"phase": "前期", "node_title": "节点"}],
                "summary": "选角计划",
            },
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    saved = novel["client"].get(
        f"/api/v1/novel-assistant/drafts/{created.json()['item']['id']}", headers=headers)
    assert saved.status_code == 200
    assert saved.json()["item"]["payload"]["cast_plan"]["summary"] == "选角计划"


def test_adopt_stage_constructs_skips_seed_and_imports_workbench_entities(novel):
    headers = novel["headers"]["writer"]
    client = novel["client"]
    response = client.post(
        "/api/v1/novel-assistant/new-novel/projects",
        json={
            "project": {
                "title": "阶段带入测试", "genre": "玄幻", "setting": "魔法与机械并存的异世大陆",
                "tone": "热血爽快", "target_length": "中篇", "target_word_count": 300000,
                "volume_ratio": "343", "premise": "测试带入", "protagonist_goal": "测试目标",
                "protagonist_mode": "single_male",
            },
            "template_refs": {"world_ids": [], "character_ids": [], "plot_ids": []},
            "stage_constructs": {
                "world": {"summary": "魔法与机械并存的异世大陆，裂隙灾变频发。",
                          "key_points": ["力量使用必须付出代价", "势力冲突推动升级", "裂隙灾变改变秩序"]},
                "faction": {"summary": "测试势力构造。", "key_points": []},
                "character": {"summary": "测试角色构造。", "key_points": []},
                "plot": {"summary": "测试剧情构造。", "key_points": []},
                "plot_skeleton": {"phases": [
                    {"phase": "前期", "nodes": [{"title": "开局节点"}]},
                    {"phase": "中期", "nodes": [{"title": "中期节点"}]},
                    {"phase": "后期", "nodes": [{"title": "后期节点"}]},
                ]},
                "factions": [{
                    "name": "青灵盟", "alignment": "中立", "behavior": "守序",
                    "goal": "守住边城", "resources": "边城商铺", "conflict": "资源被封锁",
                    "relation": "与主角结盟",
                }],
                "characters": [{
                    "name": "林河", "role": "主角", "faction": "青灵盟",
                    "identity": "边城少年", "motivation": "查明真相", "conflict": "被体制排挤",
                    "arc": "从谨慎到担当", "traits": ["沉稳", "重情"],
                }],
                "lifecycle_plan": {
                    "factions": [{"name": "青灵盟", "lifecycle_stage": "贯穿全文",
                                  "active_nodes": ["开局节点"]}],
                    "characters": [{"name": "林河", "lifecycle_stage": "贯穿全文",
                                    "active_nodes": ["开局节点"]}],
                },
            },
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    plan_id = response.json()["plan"]["id"]
    adopted = client.post(
        f"/api/v1/creation-plans/{plan_id}/adopt-stage-constructs", headers=headers)
    assert adopted.status_code == 200, adopted.text
    data = adopted.json()
    assert data["plan"]["world_seed"]["core_concept"]
    assert data["plan"]["stage"] == "characters"
    assert data["imported_factions"] == 1 and data["imported_characters"] == 1
    entities = client.get(
        f"/api/v1/creation-plans/{plan_id}/entities", headers=headers).json()["items"]
    assert {item["kind"] for item in entities} == {"faction", "character"}
    worlds = client.get(
        "/api/v1/worlds", params={"project_id": response.json()["project"]["id"]},
        headers=headers).json()["items"]
    assert len(worlds) == 1 and worlds[0]["title"] == "世界观种子"
