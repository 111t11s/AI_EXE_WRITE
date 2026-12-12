"""世界观模板库：对话整理、保存、列表与删除。"""

from agents import writing_agents as agents
from api.writing_schemas import WorldTemplateChatReply, WorldTemplateDraft
from test_character_generation import novel  # noqa: F401 - pytest fixture


def test_world_template_chat_save_list_delete(novel, monkeypatch):
    template = WorldTemplateDraft(
        name="灵脉旧城", source="测试书", genre="玄幻", era="旧城历 340 年",
        main_regions="旧城、灵脉井、外环", civilization_level="蒸汽与灵脉并存",
        core_concept="所有力量都要用记忆交换", special_feature="灵脉会记住借力者",
        allowed="借灵脉短时改写现实", forbidden="不能对灵脉说出真名",
        power_core="灵脉共鸣", use_conditions="必须持有旧印",
        costs="失去一段记忆", failure_consequences="被旧城识别为债务人",
        countermeasures="封印旧印", summary="一座靠灵脉运转的旧城。",
        analysis="力量、代价与禁区形成闭环，适合推动人物选择。")
    def fake_generate(role, context, profile=None):
        assert context["analysis_mode"] == "规则体系"
        return WorldTemplateChatReply(reply="我把它整理成可执行的世界规则。", template=template)
    monkeypatch.setattr(agents, "generate", fake_generate)
    response = novel["client"].post(
        "/api/v1/world-templates/chat",
        json={"name": "灵脉旧城", "source": "测试书", "analysis_mode": "规则体系",
              "messages": [{"role": "user", "content": "所有力量都要用记忆交换"}]},
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    candidate = response.json()["template"]
    saved = novel["client"].post("/api/v1/world-templates", json={"templates": [candidate]},
                                 headers=novel["headers"]["writer"])
    assert saved.status_code == 200, saved.text
    item = saved.json()["items"][0]
    assert item["power_core"] == "灵脉共鸣"

    listed = novel["client"].get("/api/v1/world-templates", headers=novel["headers"]["writer"])
    assert any(row["name"] == "灵脉旧城" for row in listed.json()["items"])
    assert novel["client"].delete(f"/api/v1/world-templates/{item['id']}",
                                  headers=novel["headers"]["writer"]).status_code == 204
