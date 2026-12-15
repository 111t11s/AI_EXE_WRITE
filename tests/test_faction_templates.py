"""势力模板库：对话、保存、列表与删除。"""

from agents import writing_agents as agents
from api.writing_schemas import FactionTemplateChatReply, FactionTemplateDraft
from test_character_generation import novel  # noqa: F401 - pytest fixture


def _wait_job(client, headers, job_id):
    events = client.get(f"/api/v1/generation-jobs/{job_id}/events", headers=headers)
    assert "event: result" in events.text and "event: error" not in events.text, events.text
    return client.get(f"/api/v1/generation-jobs/{job_id}", headers=headers).json()


def test_faction_template_batch_launches_children_concurrently(novel, monkeypatch):
    import threading

    headers = novel["headers"]["writer"]
    client = novel["client"]
    barrier = threading.Barrier(3)

    def fake(role, context, profile=None):
        assert role is agents.FACTION_TEMPLATE_CHAT
        barrier.wait(timeout=5)
        return FactionTemplateChatReply(
            reply="已整理势力结构。",
            template=FactionTemplateDraft(
                name=context["name"], source=context["source"], faction_type="宗门",
                summary=f"{context['name']}的势力概括。", members=[]))

    monkeypatch.setattr(agents, "generate", fake)
    response = client.post(
        "/api/v1/faction-templates/analyze/batch/tasks",
        json={"items": [
            {"name": "云岚宗", "source": "斗破苍穹", "cut_in_goal": "权力结构"},
            {"name": "萧家", "source": "斗破苍穹"},
            {"name": "荒古世家", "source": "遮天", "cut_in_goal": "家族势力"},
        ]},
        headers=headers)
    assert response.status_code == 202, response.text
    job = _wait_job(client, headers, response.json()["id"])
    assert job["kind"] == "faction_template_batch" and job["status"] == "completed"
    assert job["result"]["completed_count"] == 3 and job["result"]["failed_count"] == 0
    assert [item["name"] for item in job["result"]["items"]] == ["云岚宗", "萧家", "荒古世家"]
    listed = client.get("/api/v1/faction-templates", headers=headers).json()["items"]
    assert {"云岚宗", "萧家", "荒古世家"} <= {row["name"] for row in listed}
    tasks = client.get("/api/v1/generation-jobs?category=templates", headers=headers).json()
    assert any(row["id"] == job["id"] and row["kind"] == "faction_template_batch"
               for row in tasks["items"])


def test_faction_template_chat_save_list_delete(novel, monkeypatch):
    template = FactionTemplateDraft(
        name="青云宗", source="测试书", genre="仙侠", faction_type="宗门",
        goal="守住灵脉井", doctrine="以旧约为纲", resources="灵脉井、外门弟子",
        territory="青云山", structure="宗主—长老—内门外门", history="三百年前立宗",
        allies="林家", enemies="魂殿", conflict="灵脉枯竭与外部争夺",
        summary="以灵脉井为核心资源的名门正派。", analysis="资源、理念和外部敌人形成稳定冲突。")
    def fake_generate(role, context, profile=None):
        assert context["cut_in_goal"] == "势力生态"
        assert context["faction_info"] == ""
        return FactionTemplateChatReply(reply="我把它整理成可执行的势力结构。", template=template)
    monkeypatch.setattr(agents, "generate", fake_generate)
    response = novel["client"].post(
        "/api/v1/faction-templates/chat",
        json={"name": "青云宗", "source": "测试书", "cut_in_goal": "势力生态",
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
