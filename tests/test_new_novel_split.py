"""新建小说拆分：关键势力构造 → 势力体系检查 → 关键角色构造。"""

from agents import writing_agents as agents
from api.faction_audit import precheck_factions
from api.writing_schemas import (CreationCharacterOnlyRoster, CreationFactionAudit,
                                 CreationFactionAuditEvidence, CreationFactionAuditFinding,
                                 CreationFactionRoster, CreationRosterCharacter,
                                 CreationRosterFaction)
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


def test_faction_roster_generates_only_factions(novel, monkeypatch):
    seen = {}

    def generate(role, context, profile=None):
        seen["role"] = role
        seen.update(context)
        return CreationFactionRoster(
            factions=[CreationRosterFaction(**FACTION_LAMP)],
            summary="围绕灯税与旧约的势力格局。", key_points=["灯楼掌握旧约"])

    monkeypatch.setattr(agents, "generate", generate)
    response = novel["client"].post("/api/v1/novel-assistant/faction-roster",
                                    json=roster_payload(), headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert seen["role"] is agents.CREATION_FACTION_ROSTER
    assert seen["faction_count"] == 1
    assert seen["selected_templates"][0]["name"] == "剑来"
    assert body["factions"][0]["name"] == "灯楼"
    assert body["factions"][0]["power_rank"] == "一流"
    assert body["factions"][0]["special_limit"] == "点灯需献祭一段记忆"
    assert "characters" not in body

    no_world = {**roster_payload(), "selected_names": [], "selected_templates": []}
    missing = novel["client"].post("/api/v1/novel-assistant/faction-roster",
                                   json=no_world, headers=novel["headers"]["writer"])
    assert missing.status_code == 422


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
        "selected_names": ["角色模板甲"], "selected_templates": [{"name": "角色模板甲"}],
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
        "faction_roster": {"factions": [FACTION_LAMP], "summary": "势力格局", "key_points": ["灯楼"]},
        "faction_audit": {"verdict": "pass", "summary": "通过", "findings": [], "limitations": [],
                          "factions_hash": "abc"},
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
    assert saved["chats"]["faction"][0]["content"] == "生成势力"
