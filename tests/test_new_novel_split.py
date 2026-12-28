"""新建小说拆分：关键势力构造 → 势力体系检查 → 关键角色构造。"""

from agents import writing_agents as agents
from agents.faction_structures import (COMMON_FACTION_NAMES, common_faction_names,
                                       contains_forbidden_foreign_name,
                                       is_historical_faction_name)
from api.faction_audit import precheck_factions
from api.writing_schemas import (CreationCharacterOnlyRoster, CreationFactionAudit,
                                 CreationFactionAuditEvidence, CreationFactionAuditFinding,
                                 CreationFactionRoster, CreationRosterCharacter,
                                 CreationRosterFaction, CreationOutlineFlow,
                                 CreationFlowNode, CreationFlowCharacterPath,
                                 CreationOutlineAudit, CreationOutlineAuditFinding,
                                 CreationOutlineAuditEvidence)
from test_character_generation import novel  # noqa: F401 - pytest fixture


WORLD = {"name": "剑来", "power_core": "灵脉借力以记忆为代价", "forbidden": "不可复活死者",
         "costs": "每次借力失去一段记忆"}

FACTION_LAMP = {
    "name": "灯楼", "template_source": "势力模板甲", "alignment": "利己之恶", "behavior": "守序",
    "power_rank": "一流", "base_power": "三千灯卫与两座灵脉井",
    "special_power": "引魂灯", "special_limit": "点灯需献祭一段记忆",
    "goal": "守住旧约与灯税", "resources": "灯楼与旧约", "conflict": "与守灯司争夺旧约",
    "relation": "与守灯司敌对",
}


def roster_payload():
    return {
        "stage": "faction", "title": "归墟灯", "genre": "东方玄幻", "styles": "冷峻克制",
        "selected_names": ["剑来"], "selected_templates": [WORLD],
        "faction_names": ["势力模板甲"], "faction_templates": [{"name": "势力模板甲", "goal": "收灯税"}],
        "messages": [{"role": "user", "content": "生成关键势力"}],
    }


def test_common_faction_names_are_fixed_by_genre():
    assert common_faction_names("东方玄幻", 4) == ["青云宗", "天剑门", "万剑阁", "丹霞谷"]
    assert common_faction_names("历史权谋", 4) == ["昆仑盟", "泰山军", "东海阁", "蓬莱会"]
    assert common_faction_names("未知题材", 2) == ["青云宗", "天机阁"]
    assert is_historical_faction_name("昆仑盟")
    assert is_historical_faction_name("玄鸟司")
    assert is_historical_faction_name("泰山盟")
    assert not is_historical_faction_name("塔罗会")
    for genre in [*COMMON_FACTION_NAMES, "历史"]:
        assert not any(contains_forbidden_foreign_name(name)
                       for name in common_faction_names(genre, 16))


def test_faction_roster_generates_only_factions(novel, monkeypatch):
    seen = {}

    def generate(role, context, profile=None):
        seen["role"] = role
        seen.update(context)
        return CreationFactionRoster(
            factions=[CreationRosterFaction(**{**FACTION_LAMP, "name": "青云宗"})],
            summary="围绕灯税与旧约的势力格局。", key_points=["灯楼掌握旧约"])

    monkeypatch.setattr(agents, "generate", generate)
    response = novel["client"].post("/api/v1/novel-assistant/faction-roster",
                                    json=roster_payload(), headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert seen["role"] is agents.CREATION_FACTION_ROSTER
    assert seen["faction_count"] == 1
    assert seen["selected_templates"][0]["name"] == "剑来"
    assert body["factions"][0]["name"] == "青云宗"
    assert body["factions"][0]["power_rank"] == "一流"
    assert body["factions"][0]["special_limit"] == "点灯需献祭一段记忆"
    assert "characters" not in body

    no_world = {**roster_payload(), "selected_names": [], "selected_templates": []}
    missing = novel["client"].post("/api/v1/novel-assistant/faction-roster",
                                   json=no_world, headers=novel["headers"]["writer"])
    assert missing.status_code == 422


def test_faction_roster_must_use_fixed_common_names(novel, monkeypatch):
    contexts = []

    def generate(role, context, profile=None):
        contexts.append(context)
        return CreationFactionRoster(
            factions=[CreationRosterFaction(**FACTION_LAMP)],
            summary="使用了名单外名称。", key_points=[])

    monkeypatch.setattr(agents, "generate", generate)
    payload = roster_payload()
    payload.update({"faction_names": [], "faction_templates": []})
    response = novel["client"].post("/api/v1/novel-assistant/faction-roster",
                                    json=payload, headers=novel["headers"]["writer"])
    assert response.status_code == 502
    assert "固定常用名库" in response.json()["detail"]
    assert len(contexts) == 2
    assert contexts[0]["common_faction_names"] == common_faction_names("东方玄幻")


def test_faction_roster_accepts_historical_classic_composition(novel, monkeypatch):
    def generate(role, context, profile=None):
        assert context["historical_name_sources"]["山岳"]
        return CreationFactionRoster(
            factions=[CreationRosterFaction(**{**FACTION_LAMP, "name": "泰山盟"})],
            summary="历史题材用山川元素加势力后缀组合。", key_points=[])

    monkeypatch.setattr(agents, "generate", generate)
    payload = roster_payload()
    payload.update({"genre": "历史/权谋", "faction_names": [], "faction_templates": []})
    response = novel["client"].post("/api/v1/novel-assistant/faction-roster",
                                    json=payload, headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert response.json()["factions"][0]["name"] == "泰山盟"


def test_faction_audit_rejects_unverifiable_quotes_and_adds_precheck(novel, monkeypatch):
    valid = CreationFactionAuditFinding(
        category="special_power", severity="fix", title="引魂灯代价过轻",
        detail="引魂灯只消耗一段记忆，却能照亮整座城，强度与一流势力不匹配。",
        factions=["灯楼"], evidence=[CreationFactionAuditEvidence(
            source="灯楼", field="special_power", quote="引魂灯")],
        suggestion="提高引魂灯的记忆代价或增加反制方式。")
    fake = CreationFactionAudit(summary="发现一处特殊力量问题。", findings=[valid])
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: fake)
    payload = {key: value for key, value in roster_payload().items()
               if key not in {"stage", "messages"}}
    payload["factions"] = [FACTION_LAMP]
    response = novel["client"].post("/api/v1/novel-assistant/faction-audit",
                                    json=payload, headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["verdict"] == "needs_revision"
    assert any(item["title"] == "引魂灯代价过轻" for item in body["findings"])
    assert body["factions_hash"]

    # 引文对不上资料：该结论应被丢弃并写入 limitations。
    bad = CreationFactionAuditFinding(
        category="basic_power", severity="fix", title="编造的问题",
        detail="模型凭空编造的问题。", factions=["灯楼"],
        evidence=[CreationFactionAuditEvidence(source="灯楼", field="goal", quote="不存在的原文")],
        suggestion="无需处理。")
    monkeypatch.setattr(agents, "generate",
                        lambda *args, **kwargs: CreationFactionAudit(summary="没有发现其他问题。", findings=[bad]))
    response = novel["client"].post("/api/v1/novel-assistant/faction-audit",
                                    json=payload, headers=novel["headers"]["writer"])
    body = response.json()
    assert body["verdict"] == "pass"
    assert all(item["title"] != "编造的问题" for item in body["findings"])
    assert any("1 条" in text for text in body["limitations"])

    # 确定性预检：缺少力量梯队必须判 fix。
    broken = {**FACTION_LAMP, "power_rank": ""}
    payload["factions"] = [broken]
    monkeypatch.setattr(agents, "generate",
                        lambda *args, **kwargs: CreationFactionAudit(summary="已检查。", findings=[]))
    response = novel["client"].post("/api/v1/novel-assistant/faction-audit",
                                    json=payload, headers=novel["headers"]["writer"])
    body = response.json()
    assert body["verdict"] == "needs_revision"
    assert any(item["title"] == "缺少力量梯队定位" for item in body["findings"])


def test_faction_precheck_requires_special_power_and_limit():
    faction = CreationRosterFaction(**{**FACTION_LAMP, "special_power": "", "special_limit": ""})
    titles = {item["title"] for item in precheck_factions([faction])}
    assert "缺少特殊力量说明" in titles
    no_limit = CreationRosterFaction(**{**FACTION_LAMP, "special_limit": ""})
    titles = {item["title"] for item in precheck_factions([no_limit])}
    assert "特殊力量缺少代价或限制" in titles


def test_character_roster_from_existing_factions(novel, monkeypatch):
    seen = {}

    def generate(role, context, profile=None):
        seen["role"] = role
        seen.update(context)
        return CreationCharacterOnlyRoster(
            characters=[CreationRosterCharacter(
                name="沈砚", role="主角", template_source="角色模板甲", identity="守灯人",
                motivation="收齐灯税", conflict="与旧约冲突", arc="从守约到破约", faction="灯楼")],
            summary="围绕灯楼与旧约的角色格局。", key_points=["主角来自灯楼"])

    monkeypatch.setattr(agents, "generate", generate)
    payload = {
        "stage": "character", "title": "归墟灯", "genre": "东方玄幻", "styles": "冷峻克制",
        "roster_mode": "characters_only",
        "selected_names": ["角色模板甲"],
        "selected_templates": [{"name": "角色模板甲", "category": "主角", "role_position": "主角",
                                "role_functions": ["男主"], "lead_candidate": True}],
        "factions": [FACTION_LAMP], "faction_names": ["灯楼"],
        "messages": [{"role": "user", "content": "生成关键角色"}],
    }
    response = novel["client"].post("/api/v1/novel-assistant/character-roster",
                                    json=payload, headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert seen["role"] is agents.CREATION_CHARACTER_ROSTER_FROM_FACTIONS
    assert seen["faction_names"] == ["灯楼"]
    assert seen["count"] == 1
    body = response.json()
    assert body["characters"][0]["faction"] == "灯楼"
    assert body["characters"][0]["template_category"] == "主角"
    assert body["characters"][0]["template_role_position"] == "主角"
    assert body["characters"][0]["template_functions"] == ["男主"]
    assert body["characters"][0]["can_be_protagonist"] is True
    assert "factions" not in body

    def invented(*args, **kwargs):
        return CreationCharacterOnlyRoster(
            characters=[CreationRosterCharacter(name="沈砚", role="主角", faction="不存在的势力")],
            summary="编造势力。", key_points=[])

    monkeypatch.setattr(agents, "generate", invented)
    bad = novel["client"].post("/api/v1/novel-assistant/character-roster",
                               json=payload, headers=novel["headers"]["writer"])
    assert bad.status_code == 502


def test_split_draft_persists_v4_fields(novel):
    headers = novel["headers"]["writer"]
    payload = {
        "flow_version": 4, "stage": 2, "completed_stages": [1],
        "draft": {"adaptation_mode": "elements"},
        "faction_roster": {"factions": [FACTION_LAMP], "summary": "势力格局", "key_points": ["灯楼"]},
        "faction_audit": {"verdict": "pass", "summary": "通过", "findings": [], "limitations": [],
                          "factions_hash": "abc"},
        "outline_audit": {"verdict": "pass", "summary": "结构审查通过", "findings": [],
                          "limitations": [], "outline_hash": "def"},
        "chats": {"faction": [{"role": "user", "content": "生成势力"}]},
        "summaries": {"faction": {"summary": "势力格局", "key_points": ["灯楼"]}},
    }
    created = novel["client"].post("/api/v1/novel-assistant/drafts",
                                   json=payload, headers=headers)
    assert created.status_code == 201, created.text
    detail = novel["client"].get(
        f"/api/v1/novel-assistant/drafts/{created.json()['item']['id']}", headers=headers)
    assert detail.status_code == 200
    saved = detail.json()["item"]["payload"]
    assert saved["flow_version"] == 4
    assert saved["faction_roster"]["factions"][0]["name"] == "灯楼"
    assert saved["faction_audit"]["verdict"] == "pass"
    assert saved["draft"]["adaptation_mode"] == "elements"
    assert saved["outline_audit"]["outline_hash"] == "def"
    assert saved["chats"]["faction"][0]["content"] == "生成势力"


def test_faction_roster_rejects_copied_template_names_and_retries(novel, monkeypatch):
    contexts = []

    def copied(role, context, profile=None):
        contexts.append(context)
        return CreationFactionRoster(
            factions=[CreationRosterFaction(**{**FACTION_LAMP, "name": "剑来"})],
            summary="复用了世界观模板名称。", key_points=[])

    monkeypatch.setattr(agents, "generate", copied)
    response = novel["client"].post("/api/v1/novel-assistant/faction-roster",
                                    json=roster_payload(), headers=novel["headers"]["writer"])
    assert response.status_code == 502
    assert "原创性" in response.json()["detail"]
    assert len(contexts) == 2
    assert "retry_note" in contexts[1]
    assert "剑来" in contexts[0]["avoid_template_names"]
    assert "势力模板甲" in contexts[0]["avoid_template_names"]


def test_character_roster_auto_selects_one_protagonist_without_lead_template(novel, monkeypatch):
    payload = {
        "stage": "character", "title": "归墟灯", "genre": "东方玄幻",
        "roster_mode": "characters_only",
        "selected_names": ["配角模板甲"],
        "selected_templates": [{"name": "配角模板甲", "role_position": "配角",
                                "role_functions": ["组织·阵营核心"], "lead_candidate": False}],
        "factions": [FACTION_LAMP], "faction_names": ["灯楼"],
        "messages": [{"role": "user", "content": "生成关键角色"}],
    }
    monkeypatch.setattr(agents, "generate", lambda *a, **k: CreationCharacterOnlyRoster(
        characters=[CreationRosterCharacter(
            name="沈砚", role="引路人", template_source="配角模板甲", faction="灯楼")],
        summary="系统自动确定唯一主角。", key_points=[]))
    response = novel["client"].post("/api/v1/novel-assistant/character-roster",
                                    json=payload, headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    character = response.json()["characters"][0]
    assert character["is_protagonist"] is True
    assert character["can_be_protagonist"] is True
    assert character["role"].startswith("主角")


def test_character_roster_collapses_multiple_candidates(novel, monkeypatch):
    payload = {
        "stage": "character", "title": "归墟灯", "genre": "东方玄幻",
        "roster_mode": "characters_only",
        "selected_names": ["剑士模板", "盾卫模板"],
        "selected_templates": [
            {"name": "剑士模板", "role_position": "主角", "lead_candidate": True},
            {"name": "盾卫模板", "role_position": "主角", "lead_candidate": True},
        ],
        "factions": [FACTION_LAMP], "faction_names": ["灯楼"],
        "messages": [{"role": "user", "content": "生成关键角色"}],
    }
    monkeypatch.setattr(agents, "generate", lambda *a, **k: CreationCharacterOnlyRoster(
        characters=[
            CreationRosterCharacter(name="沈砚", role="主角候选·剑士", template_source="剑士模板", faction="灯楼"),
            CreationRosterCharacter(name="顾晚", role="主角候选·盾卫", template_source="盾卫模板", faction="散人"),
        ],
        summary="模型一度给出两个主角候选。", key_points=[]))
    response = novel["client"].post("/api/v1/novel-assistant/character-roster",
                                    json=payload, headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    characters = response.json()["characters"]
    assert sum(bool(item["is_protagonist"]) for item in characters) == 1
    assert sum(bool(item["can_be_protagonist"]) for item in characters) == 1
    protagonist = next(item for item in characters if item["is_protagonist"])
    others = [item for item in characters if not item["is_protagonist"]]
    assert protagonist["role"] == "主角·剑士"
    assert "主角候选" not in others[0]["role"]


def test_character_roster_allows_explicit_lead_candidate_for_core_role(novel, monkeypatch):
    payload = {
        "stage": "character", "title": "归墟灯", "genre": "东方玄幻",
        "roster_mode": "characters_only",
        "selected_names": ["引路人模板"],
        "selected_templates": [{"name": "引路人模板", "role_position": "核心角色",
                                "role_functions": ["导师·引路人", "盟友·战友"],
                                "lead_candidate": True}],
        "factions": [FACTION_LAMP], "faction_names": ["灯楼"],
        "messages": [{"role": "user", "content": "生成关键角色"}],
    }
    monkeypatch.setattr(agents, "generate", lambda role, context, profile=None: CreationCharacterOnlyRoster(
        characters=[CreationRosterCharacter(
            name="沈砚", role="引路人", template_source="引路人模板", faction="灯楼")],
        summary="引路人也可作为新书主角候选。", key_points=[]))
    response = novel["client"].post("/api/v1/novel-assistant/character-roster",
                                    json=payload, headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    character = response.json()["characters"][0]
    assert character["template_role_position"] == "核心角色"
    assert character["template_functions"] == ["导师·引路人", "盟友·战友"]
    assert character["can_be_protagonist"] is True

    from core.template_rules import template_lead_candidate
    assert template_lead_candidate({"lead_candidate": True}) is True
    assert template_lead_candidate({"role_position": "配角", "lead_candidate": False}) is False
    assert template_lead_candidate({"role_position": "主角"}) is True
    assert template_lead_candidate({"category": "主角"}) is True
    assert template_lead_candidate({"category": "女主"}) is False


def test_character_roster_marks_only_protagonist_templates(novel, monkeypatch):
    payload = {
        "stage": "character", "title": "归墟灯", "genre": "东方玄幻",
        "roster_mode": "characters_only",
        "selected_names": ["主角模板甲", "配角模板乙"],
        "selected_templates": [
            {"name": "主角模板甲", "category": "主角", "role_position": "主角",
             "role_functions": ["男主"], "lead_candidate": True},
            {"name": "配角模板乙", "category": "配角", "role_position": "配角",
             "role_functions": ["组织·阵营核心"], "lead_candidate": False},
        ],
        "factions": [FACTION_LAMP], "faction_names": ["灯楼"],
        "messages": [{"role": "user", "content": "生成关键角色"}],
    }

    def generate(role, context, profile=None):
        return CreationCharacterOnlyRoster(
            characters=[
                CreationRosterCharacter(name="沈砚", role="主角", template_source="主角模板甲",
                                        faction="灯楼"),
                CreationRosterCharacter(name="顾晚", role="配角", template_source="配角模板乙",
                                        faction="散人"),
            ],
            summary="主角与配角的对照。", key_points=["主角来自主角模板"])

    monkeypatch.setattr(agents, "generate", generate)
    response = novel["client"].post("/api/v1/novel-assistant/character-roster",
                                    json=payload, headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    characters = response.json()["characters"]
    by_name = {item["name"]: item for item in characters}
    assert by_name["沈砚"]["can_be_protagonist"] is True
    assert by_name["沈砚"]["template_category"] == "主角"
    assert by_name["沈砚"]["template_role_position"] == "主角"
    assert by_name["沈砚"]["template_functions"] == ["男主"]
    assert by_name["顾晚"]["can_be_protagonist"] is False
    assert by_name["顾晚"]["template_category"] == "配角"
    assert by_name["顾晚"]["template_role_position"] == "配角"

    # 角色姓名复制所选模板人物名时会被拒绝并重试，最终 502。
    calls = []

    def copied(role, context, profile=None):
        calls.append(context)
        return CreationCharacterOnlyRoster(
            characters=[
                CreationRosterCharacter(name="主角模板甲", role="主角", template_source="主角模板甲",
                                        faction="灯楼"),
                CreationRosterCharacter(name="顾晚", role="配角", template_source="配角模板乙",
                                        faction="散人"),
            ],
            summary="复制模板名称。", key_points=[])

    monkeypatch.setattr(agents, "generate", copied)
    rejected = novel["client"].post("/api/v1/novel-assistant/character-roster",
                                    json=payload, headers=novel["headers"]["writer"])
    assert rejected.status_code == 502
    assert len(calls) == 2
    assert "原创性" in rejected.json()["detail"]


def test_outline_flow_rejects_copied_world_template_names(novel, monkeypatch):
    flow = CreationOutlineFlow(
        start=CreationFlowNode(title="开局", summary="主角接下旧约。"),
        end=CreationFlowNode(title="结局", summary="主角还清旧约。"),
        volumes=[CreationFlowNode(title="第一卷", summary="立约", children=[
            CreationFlowNode(title="入局", summary="主角进入剑来世界。", characters=["周砚"])])],
        paths=[CreationFlowCharacterPath(name="周砚", presence="全程", volumes=["第一卷"])],
        summary="在剑来世界展开的大纲。", key_points=["开篇立约"])
    monkeypatch.setattr(agents, "generate", lambda *a, **k: flow)
    payload = {
        "stage": "world", "title": "归墟灯", "genre": "东方玄幻",
        "selected_names": ["剑来"], "selected_templates": [{"name": "剑来", "source": "测试书"}],
        "plot_names": ["完整剧情模板"], "plot_templates": [{"name": "完整剧情模板"}],
        "protagonist": {"name": "周砚"}, "characters": [{"name": "周砚"}],
        "factions": [{"name": "灯楼"}],
        "messages": [{"role": "user", "content": "生成大纲"}],
    }
    response = novel["client"].post("/api/v1/novel-assistant/outline-flow",
                                    json=payload, headers=novel["headers"]["writer"])
    assert response.status_code == 502
    assert "原创性" in response.json()["detail"]


def test_outline_audit_rejects_structural_clone_and_verifies_quotes(novel, monkeypatch):
    flow = CreationOutlineFlow(
        start=CreationFlowNode(title="开局", summary="主角被退婚，立下三年之约，然后被赶出家族。"),
        end=CreationFlowNode(title="结局", summary="主角突破成帝，重开新纪元。"),
        volumes=[CreationFlowNode(title="第一卷", summary="退婚立约与戒指老爷爷", children=[
            CreationFlowNode(title="退婚之约", summary="主角在退婚现场立下三年之约。")])],
        paths=[CreationFlowCharacterPath(name="主角", presence="全程", volumes=["第一卷"])],
        summary="废柴退婚、戒指导师与异火升级的经典路径。", key_points=["退婚立约"])
    finding = CreationOutlineAuditFinding(
        category="opening_hook", severity="fix", title="开局事件与模板同构",
        detail="主角被退婚并立三年之约，与所选世界观模板的开局事件直接对应。",
        template_refs=["斗破苍穹"], node_titles=["开局", "退婚之约"],
        evidence=[
            CreationOutlineAuditEvidence(source="斗破苍穹", field="summary",
                                         quote="退婚立下三年之约"),
            CreationOutlineAuditEvidence(source="退婚之约", field="summary",
                                         quote="主角在退婚现场立下三年之约"),
        ],
        suggestion="改成与模板不同的开局事件，并重写主角的初始困境。")
    rewritten = CreationOutlineAudit(summary="发现结构复刻问题。", findings=[finding])
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: rewritten)
    payload = {
        "title": "测试书", "genre": "东方玄幻", "styles": "冷峻克制",
        "selected_names": ["斗破苍穹"], "selected_templates": [{"name": "斗破苍穹", "source": "斗破苍穹"}],
        "plot_names": ["完美世界"], "plot_templates": [{"name": "完美世界", "source": "完美世界"}],
        "adaptation_mode": "reconstruct",
        "outline_flow": flow.model_dump(mode="json"),
        "reference_templates": [
            {"name": "斗破苍穹", "source": "斗破苍穹", "template_kind": "world",
             "summary": "主角退婚立下三年之约，戒指中寄居导师残魂。"},
            {"name": "完美世界", "source": "完美世界", "template_kind": "plot",
             "summary": "边地少年经历家族、荒域与异域大战，最终守护苍生。"},
        ],
    }
    response = novel["client"].post("/api/v1/novel-assistant/outline-audit",
                                    json=payload, headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["verdict"] == "needs_revision"
    assert any(item["title"] == "开局事件与模板同构" for item in body["findings"])
    assert body["outline_hash"]

    bad = CreationOutlineAuditFinding(
        category="opening_hook", severity="fix", title="编造的问题",
        detail="模型编造的结构问题。", template_refs=["斗破苍穹"],
        evidence=[CreationOutlineAuditEvidence(source="斗破苍穹", field="summary", quote="不存在的原文")],
        suggestion="无需处理。")
    monkeypatch.setattr(agents, "generate",
                        lambda *args, **kwargs: CreationOutlineAudit(summary="未发现其他问题。", findings=[bad]))
    rejected = novel["client"].post("/api/v1/novel-assistant/outline-audit",
                                    json=payload, headers=novel["headers"]["writer"])
    assert rejected.status_code == 200
    assert rejected.json()["verdict"] == "pass"
    assert not rejected.json()["findings"]
    assert any("1 条" in text for text in rejected.json()["limitations"])


def test_generation_context_marks_same_source_and_adaptation_mode(novel, monkeypatch):
    seen = {}

    def generate(role, context, profile=None):
        seen.update(context)
        return CreationFactionRoster(
            factions=[CreationRosterFaction(**{**FACTION_LAMP, "name": "青云宗"})],
            summary="同源模板测试。", key_points=["灯楼"])

    monkeypatch.setattr(agents, "generate", generate)
    payload = roster_payload()
    payload.update({
        "adaptation_mode": "elements",
        "selected_names": ["斗破苍穹"],
        "selected_templates": [{"name": "斗破苍穹", "source": "《斗破苍穹》"}],
        "faction_names": ["云岚宗", "魂殿"],
        "faction_templates": [{"name": "云岚宗", "source": "斗破苍穹"},
                               {"name": "魂殿", "source": "《斗破苍穹》"}],
    })
    response = novel["client"].post("/api/v1/novel-assistant/faction-roster",
                                    json=payload, headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert seen["adaptation_mode"] == "elements"
    groups = seen["same_source_groups"]
    assert groups[0]["count"] == 3
    assert set(groups[0]["names"]) == {"斗破苍穹", "云岚宗", "魂殿"}


def test_world_fusion_auxiliary_templates_reach_generation_context(novel, monkeypatch):
    seen = {}

    def generate(role, context, profile=None):
        seen.update(context)
        return CreationFactionRoster(
            factions=[CreationRosterFaction(**{**FACTION_LAMP, "name": "青云宗"})],
            summary="辅助世界观融合测试。", key_points=["灯楼"])

    monkeypatch.setattr(agents, "generate", generate)
    payload = roster_payload()
    payload.update({
        "selected_names": ["斗破苍穹"],
        "selected_templates": [{"name": "斗破苍穹", "source": "斗破苍穹"}],
        "auxiliary_world_templates": [{
            "name": "完美世界", "source": "完美世界",
            "borrow_dimensions": ["势力生态", "社会风俗"],
            "summary": "辅助参考不应带入第二套力量体系。",
        }],
        "faction_names": [], "faction_templates": [],
    })
    response = novel["client"].post("/api/v1/novel-assistant/faction-roster",
                                    json=payload, headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert seen["auxiliary_world_templates"][0]["name"] == "完美世界"
    assert seen["auxiliary_world_templates"][0]["borrow_dimensions"] == ["势力生态", "社会风俗"]
    assert "完美世界" in seen["avoid_template_names"]
    assert "青云宗" in seen["common_faction_names"]
