"""角色模板库：联网检索、保存、列表与删除。"""

from agents import writing_agents as agents
from api import character_template_api
from api.writing_schemas import CharacterTemplateDraft, CharacterTemplateList
from test_character_generation import novel  # noqa: F401 - pytest fixture


def test_character_templates_search_save_list_and_delete(novel, monkeypatch):
    headers = novel["headers"]["writer"]
    client = novel["client"]
    monkeypatch.setattr(character_template_api, "search_web",
                        lambda query, limit=8: [{"title": "经典反派盘点", "url": "https://example.com/a",
                                                 "snippet": "沈青是一个冷静克制的反派。"}])

    def fake_generate(role, context, profile=None):
        assert context["search_results"][0]["title"] == "经典反派盘点"
        return CharacterTemplateList(templates=[CharacterTemplateDraft(
            name="沈青", source="测试书", archetype="反派", summary="冷静克制的反派，目标明确。",
            traits=["冷静", "克制"], motivation="夺回旧物", conflict="与主角立场相反",
            arc="从执念到放下", appeal="压迫感", tags=["反派", "复仇"],
            source_url="https://example.com/a")])

    monkeypatch.setattr(agents, "generate", fake_generate)
    response = client.post("/api/v1/character-templates/search",
                           json={"query": "经典反派 网文"}, headers=headers)
    assert response.status_code == 200, response.text
    candidate = response.json()["templates"][0]
    assert candidate["name"] == "沈青"

    saved = client.post("/api/v1/character-templates", json={"templates": [candidate]}, headers=headers)
    assert saved.status_code == 200, saved.text
    items = saved.json()["items"]
    assert len(items) == 1 and items[0]["name"] == "沈青"

    listed = client.get("/api/v1/character-templates", headers=headers)
    assert listed.status_code == 200
    assert [item["name"] for item in listed.json()["items"]] == ["沈青"]

    removed = client.delete(f"/api/v1/character-templates/{items[0]['id']}", headers=headers)
    assert removed.status_code == 204
    assert client.get("/api/v1/character-templates", headers=headers).json()["items"] == []


def test_character_template_prompt_marks_archetype_only():
    from agents.writing_agents import character_template_prompt

    text = character_template_prompt([{"name": "沈青", "source": "测试书", "archetype": "反派",
                                       "summary": "冷静克制"}])
    assert "沈青" in text and "不要照搬姓名" in text
