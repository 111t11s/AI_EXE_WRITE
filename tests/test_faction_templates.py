"""势力模板库：对话、保存、列表与删除。"""

from agents import writing_agents as agents
from api.writing_schemas import FactionTemplateChatReply, FactionTemplateDraft
from test_character_generation import novel  # noqa: F401 - pytest fixture


def test_faction_template_chat_save_list_delete(novel, monkeypatch):
    template = FactionTemplateDraft(
        name="青云宗", source="测试书", genre="仙侠", faction_type="宗门",
        goal="守住灵脉井", doctrine="以旧约为纲", resources="灵脉井、外门弟子",
        territory="青云山", structure="宗主—长老—内门外门", history="三百年前立宗",
        allies="林家", enemies="魂殿", conflict="灵脉枯竭与外部争夺",
        summary="以灵脉井为核心资源的名门正派。", analysis="资源、理念和外部敌人形成稳定冲突。")
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: FactionTemplateChatReply(
        reply="我把它整理成可执行的势力结构。", template=template))
    response = novel["client"].post(
        "/api/v1/faction-templates/chat",
        json={"name": "青云宗", "source": "测试书",
              "messages": [{"role": "user", "content": "守住灵脉井"}]},
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    candidate = response.json()["template"]
    saved = novel["client"].post("/api/v1/faction-templates", json={"templates": [candidate]},
                                 headers=novel["headers"]["writer"])
    assert saved.status_code == 200, saved.text
    item = saved.json()["items"][0]
    assert item["faction_type"] == "宗门"
    listed = novel["client"].get("/api/v1/faction-templates", headers=novel["headers"]["writer"])
    assert any(row["name"] == "青云宗" for row in listed.json()["items"])
    assert novel["client"].delete(f"/api/v1/faction-templates/{item['id']}",
                                  headers=novel["headers"]["writer"]).status_code == 204
