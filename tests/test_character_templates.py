"""角色模板库：联网检索、保存、列表与删除。"""

from agents import writing_agents as agents
from api.writing_schemas import CharacterTemplateChatReply, CharacterTemplateDraft, CharacterTemplateList
from test_character_generation import novel  # noqa: F401 - pytest fixture


def test_character_templates_analyze_save_list_and_delete(novel, monkeypatch):
    headers = novel["headers"]["writer"]
    client = novel["client"]

    def fake_generate(role, context, profile=None):
        assert context["character"] == "萧炎"
        assert context["work"] == "斗破苍穹"
        return CharacterTemplateList(templates=[CharacterTemplateDraft(
            name="萧炎", source="斗破苍穹", category="主角", archetype="主角", summary="从天才跌落，在屈辱与修炼中重新站起。",
            traits=["坚韧", "重情"], motivation="证明自己并守护重要的人", conflict="与宗门和强权对抗",
            arc="从被退婚的少年到炎帝", appeal="逆境翻盘的爽感", tags=["主角", "成长"],
            source_url="", analysis="从被退婚的低谷、三年之约和一次次越级战斗，可以推出他的坚韧与重情。")])

    monkeypatch.setattr(agents, "generate", fake_generate)
    response = client.post("/api/v1/character-templates/analyze",
                           json={"character": "萧炎", "work": "斗破苍穹"}, headers=headers)
    assert response.status_code == 200, response.text
    candidate = response.json()["templates"][0]
    assert candidate["name"] == "萧炎"
    assert candidate["source"] == "斗破苍穹"

    saved = client.post("/api/v1/character-templates", json={"templates": [candidate]}, headers=headers)
    assert saved.status_code == 200, saved.text
    items = saved.json()["items"]
    assert len(items) == 1 and items[0]["name"] == "萧炎"
    assert items[0]["analysis"].startswith("从被退婚")
    assert items[0]["category"] == "主角"

    listed = client.get("/api/v1/character-templates", headers=headers)
    assert listed.status_code == 200
    assert [item["name"] for item in listed.json()["items"]] == ["萧炎"]

    removed = client.delete(f"/api/v1/character-templates/{items[0]['id']}", headers=headers)
    assert removed.status_code == 204
    assert client.get("/api/v1/character-templates", headers=headers).json()["items"] == []


def test_character_template_prompt_marks_archetype_only():
    from agents.writing_agents import character_template_prompt

    text = character_template_prompt([{"name": "沈青", "source": "测试书", "archetype": "反派",
                                       "summary": "冷静克制"}])
    assert "沈青" in text and "不要照搬姓名" in text


def test_shared_character_template_visible_to_other_accounts(novel):
    headers = novel["headers"]["writer"]
    other = novel["headers"]["other"]
    client = novel["client"]
    candidate = CharacterTemplateDraft(
        name="共享原型", source="测试书", archetype="盟友", summary="可以共享的模板。").model_dump()
    saved = client.post("/api/v1/character-templates", json={"templates": [candidate]}, headers=headers)
    assert saved.status_code == 200, saved.text
    item = saved.json()["items"][0]
    shared = client.patch(f"/api/v1/character-templates/{item['id']}", json={"shared": True}, headers=headers)
    assert shared.status_code == 200, shared.text
    assert shared.json()["item"]["is_shared"] is True

    visible = client.get("/api/v1/character-templates", headers=other)
    assert visible.status_code == 200
    assert any(row["name"] == "共享原型" and row["is_shared"] for row in visible.json()["items"])
    assert client.patch(f"/api/v1/character-templates/{item['id']}", json={"shared": False},
                        headers=other).status_code == 404
    assert client.delete(f"/api/v1/character-templates/{item['id']}", headers=other).status_code == 404

    client.patch(f"/api/v1/character-templates/{item['id']}", json={"shared": False}, headers=headers)
    hidden = client.get("/api/v1/character-templates", headers=other)
    assert all(row["name"] != "共享原型" for row in hidden.json()["items"])


def test_character_template_chat_updates_live_summary(novel, monkeypatch):
    used = {}

    def fake_generate(role, context, profile=None):
        used.update(context)
        return CharacterTemplateChatReply(
            reply="你补充的三年之约能解释他的隐忍，我把它写进经历与动机。",
            template=CharacterTemplateDraft(
                name="萧炎", source="斗破苍穹", category="主角", archetype="主角",
                summary="从天才跌落，在三年之约与持续修炼中重建尊严。",
                traits=["坚韧", "重情"], motivation="证明自己并守护重要的人",
                conflict="与宗门和强权对抗", arc="从被退婚的少年到炎帝",
                appeal="逆境翻盘", analysis="从三年之约和越级战斗可以推出他的隐忍与重情。"))

    monkeypatch.setattr(agents, "generate", fake_generate)
    response = novel["client"].post(
        "/api/v1/character-templates/chat",
        json={"character": "萧炎", "work": "斗破苍穹",
              "messages": [{"role": "user", "content": "重点分析三年之约"}]},
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert response.json()["template"]["name"] == "萧炎"
    assert used["messages"][-1]["content"] == "重点分析三年之约"


def test_update_existing_character_template(novel):
    headers = novel["headers"]["writer"]
    candidate = CharacterTemplateDraft(
        name="可扩展角色", source="测试书", category="配角", summary="旧简介。").model_dump()
    saved = novel["client"].post("/api/v1/character-templates",
                                 json={"templates": [candidate]}, headers=headers)
    item = saved.json()["items"][0]
    updated = novel["client"].put(
        f"/api/v1/character-templates/{item['id']}",
        json={"name": "可扩展角色", "source": "测试书", "category": "配角",
              "summary": "扩展后的简介。", "analysis": "扩展后的分析。"},
        headers=headers)
    assert updated.status_code == 200, updated.text
    assert updated.json()["item"]["summary"] == "扩展后的简介。"
    assert updated.json()["item"]["analysis"] == "扩展后的分析。"
    denied = novel["client"].put(
        f"/api/v1/character-templates/{item['id']}",
        json={"name": "可扩展角色", "source": "测试书", "summary": "越权。"},
        headers=novel["headers"]["other"])
    assert denied.status_code == 404


def test_character_template_chat_keeps_existing_template_if_model_omits(novel, monkeypatch):
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: CharacterTemplateChatReply(
        reply="这一轮先记下你的补充。", template=None))
    existing = CharacterTemplateDraft(
        name="林动", source="武动乾坤", category="主角", summary="已有个性总结。").model_dump()
    response = novel["client"].post(
        "/api/v1/character-templates/chat",
        json={"character": "林动", "work": "武动乾坤",
              "messages": [{"role": "user", "content": "细化战斗风格"}],
              "template": existing},
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert response.json()["template"]["summary"] == "已有个性总结。"


def test_character_template_normalizes_same_name_and_source(novel):
    headers = novel["headers"]["writer"]
    first = CharacterTemplateDraft(name="归一角色", source="测试书", category="配角",
                                   summary="第一版。").model_dump()
    created = novel["client"].post("/api/v1/character-templates",
                                   json={"templates": [first]}, headers=headers).json()
    assert created["created"] == 1 and created["updated"] == 0
    again = dict(first, summary="新角度合并后的第二版。")
    merged = novel["client"].post("/api/v1/character-templates",
                                  json={"templates": [again]}, headers=headers).json()
    assert merged["created"] == 0 and merged["updated"] == 1
    assert len([item for item in merged["items"] if item["name"] == "归一角色"]) == 1
    assert next(item for item in merged["items"] if item["name"] == "归一角色")["summary"] == "新角度合并后的第二版。"


def test_character_template_supports_charm_detail(novel):
    from agents import writing_agents as agents
    from db.character_templates import _category

    assert "角色魅力" in agents.CHARACTER_TEMPLATE_ANALYST.task
    assert "角色魅力" in agents.CHARACTER_TEMPLATE_CHAT.task
    # 角色魅力是人物详情字段，不再作为角色类型分类。
    assert _category("角色魅力", "主角", "某人") == "主角"
    assert _category("", "魅力型角色", "某人") == "其他"

    headers = novel["headers"]["writer"]
    charm = "冷静外壳下的可靠感：每次冒险前先算代价，却总在关键时刻替同伴兜底。"
    candidate = CharacterTemplateDraft(
        name="魅力角色", source="测试书", category="主角",
        summary="主要魅力来自反差与行动力。", charm=charm).model_dump()
    saved = novel["client"].post("/api/v1/character-templates",
                                 json={"templates": [candidate]}, headers=headers)
    assert saved.status_code == 200, saved.text
    item = saved.json()["items"][0]
    assert item["category"] == "主角"
    assert item["charm"] == charm
    updated = novel["client"].put(
        f"/api/v1/character-templates/{item['id']}",
        json={"name": "魅力角色", "source": "测试书", "category": "主角",
              "summary": "主要魅力来自反差与行动力。",
              "charm": "补充后的角色魅力。"}, headers=headers)
    assert updated.status_code == 200, updated.text
    assert updated.json()["item"]["charm"] == "补充后的角色魅力。"
