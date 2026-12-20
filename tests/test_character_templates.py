"""角色模板库：联网检索、保存、列表与删除。"""

import pytest
from pydantic import ValidationError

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


def test_character_template_supports_skills_archive(novel):
    assert "技能档案" in agents.CHARACTER_TEMPLATE_ANALYST.task
    assert "技能档案" in agents.CHARACTER_TEMPLATE_CHAT.task
    headers = novel["headers"]["writer"]
    client = novel["client"]
    with_skills = CharacterTemplateDraft(
        name="技能角色", source="测试书", summary="会多种技能。", skills="御剑术、炼丹、阵法。").model_dump()
    saved = client.post("/api/v1/character-templates", json={"templates": [with_skills]}, headers=headers)
    assert saved.status_code == 200, saved.text
    item = next(row for row in saved.json()["items"] if row["name"] == "技能角色")
    assert item["skills"] == "御剑术、炼丹、阵法。"
    empty = CharacterTemplateDraft(
        name="无技能角色", source="测试书", summary="没有技能。", skills="").model_dump()
    saved = client.post("/api/v1/character-templates", json={"templates": [empty]}, headers=headers)
    assert saved.status_code == 200, saved.text
    item = next(row for row in saved.json()["items"] if row["name"] == "无技能角色")
    assert item["skills"] == ""
    target = next(row for row in client.get("/api/v1/character-templates", headers=headers).json()["items"]
                  if row["name"] == "技能角色")
    updated = CharacterTemplateDraft(
        name="技能角色", source="测试书", summary="会多种技能。", skills="新增体术。").model_dump()
    updated_response = client.put(
        f"/api/v1/character-templates/{target['id']}", json=updated, headers=headers)
    assert updated_response.status_code == 200, updated_response.text
    assert updated_response.json()["item"]["skills"] == "新增体术。"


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


def _wait_template_job(client, headers, job_id):
    events = client.get(f"/api/v1/generation-jobs/{job_id}/events", headers=headers)
    assert "event: result" in events.text and "event: error" not in events.text, events.text
    return client.get(f"/api/v1/generation-jobs/{job_id}", headers=headers).json()


def test_character_template_analysis_task_saves_templates(novel, monkeypatch):
    headers = novel["headers"]["writer"]

    def fake(role, context, profile=None):
        assert context["character"] == "萧炎"
        return CharacterTemplateList(templates=[CharacterTemplateDraft(
            name="萧炎", source="斗破苍穹", category="主角", summary="从天才跌落再崛起。",
            charm="逆境翻盘与重情重义。")])

    monkeypatch.setattr(agents, "generate", fake)
    created = novel["client"].post(
        "/api/v1/character-templates/analyze/tasks",
        json={"character": "萧炎", "work": "斗破苍穹"}, headers=headers)
    assert created.status_code == 202, created.text
    job = _wait_template_job(novel["client"], headers, created.json()["id"])
    assert job["kind"] == "character_template" and job["status"] == "completed"
    assert job["result"]["created"] == 1 and job["result"]["updated"] == 0
    listed = novel["client"].get("/api/v1/character-templates", headers=headers).json()["items"]
    assert any(item["name"] == "萧炎" and item["charm"] == "逆境翻盘与重情重义。" for item in listed)
    tasks = novel["client"].get(
        "/api/v1/generation-jobs?category=templates", headers=headers).json()
    assert any(row["id"] == job["id"] for row in tasks["items"])


def test_character_template_extension_task_regenerates_and_saves(novel, monkeypatch):
    headers = novel["headers"]["writer"]
    seed = CharacterTemplateDraft(
        name="白夜", source="轮回乐园", category="主角", summary="旧总结。").model_dump()
    saved = novel["client"].post(
        "/api/v1/character-templates", json={"templates": [seed]}, headers=headers).json()
    item = saved["items"][0]
    seen = {}

    def fake(role, context, profile=None):
        seen.update(context)
        return CharacterTemplateChatReply(
            reply="已按补充内容更新。",
            template=CharacterTemplateDraft(
                name="白夜", source="轮回乐园", category="主角",
                summary="扩展后的总结。", charm="冷静外壳下的可靠感。"))

    monkeypatch.setattr(agents, "generate", fake)
    response = novel["client"].post(
        f"/api/v1/character-templates/{item['id']}/extend/tasks",
        json={"messages": [{"role": "user", "content": "补充他为什么有魅力"}]},
        headers=headers)
    assert response.status_code == 202, response.text
    job = _wait_template_job(novel["client"], headers, response.json()["id"])
    assert job["kind"] == "character_template_extend" and job["status"] == "completed"
    assert seen["messages"][-1]["content"] == "补充他为什么有魅力"
    assert seen["template"]["summary"] == "旧总结。"
    assert job["result"]["template"]["summary"] == "扩展后的总结。"
    listed = novel["client"].get("/api/v1/character-templates", headers=headers).json()["items"]
    updated = next(row for row in listed if row["id"] == item["id"])
    assert updated["summary"] == "扩展后的总结。"
    assert updated["charm"] == "冷静外壳下的可靠感。"
    denied = novel["client"].post(
        f"/api/v1/character-templates/{item['id']}/extend/tasks",
        json={"messages": [{"role": "user", "content": "越权"}]},
        headers=novel["headers"]["other"])
    assert denied.status_code == 404


def test_character_template_batch_splits_child_tasks(novel, monkeypatch):
    headers = novel["headers"]["writer"]

    def fake(role, context, profile=None):
        if context["character"] == "失败角色":
            raise RuntimeError("模拟模型失败")
        return CharacterTemplateList(templates=[CharacterTemplateDraft(
            name=context["character"], source=context.get("work", ""), summary="生成的角色模板。")])

    monkeypatch.setattr(agents, "generate", fake)
    response = novel["client"].post(
        "/api/v1/character-templates/analyze/batch/tasks",
        json={"items": [{"character": "甲", "work": "书一"}, {"character": "失败角色"},
                        {"character": "乙", "genre": "玄幻"}]},
        headers=headers)
    assert response.status_code == 202, response.text
    job = _wait_template_job(novel["client"], headers, response.json()["id"])
    assert job["kind"] == "character_template_batch" and job["status"] == "completed"
    result = job["result"]
    assert result["total"] == 3 and result["completed_count"] == 2 and result["failed_count"] == 1
    assert any("失败角色" in warning for warning in result["warnings"])
    children = novel["client"].get(
        f"/api/v1/generation-jobs/{job['id']}/children", headers=headers)
    assert children.status_code == 200
    child_items = children.json()["items"]
    assert len(child_items) == 3
    assert {row["kind"] for row in child_items} == {"character_template"}
    listed = novel["client"].get("/api/v1/character-templates", headers=headers).json()["items"]
    names = {row["name"] for row in listed}
    assert {"甲", "乙"} <= names and "失败角色" not in names


def test_character_template_key_fields_allow_2500_chars(novel):
    assert "2500" in agents.CHARACTER_TEMPLATE_ANALYST.task
    assert "2500" in agents.CHARACTER_TEMPLATE_CHAT.task
    headers = novel["headers"]["writer"]
    long_text = "长" * 2500
    candidate = CharacterTemplateDraft(
        name="长字段角色", source="测试书", summary=long_text,
        motivation=long_text, conflict=long_text, arc=long_text,
        appeal=long_text, charm=long_text, analysis=long_text).model_dump()
    saved = novel["client"].post(
        "/api/v1/character-templates", json={"templates": [candidate]}, headers=headers)
    assert saved.status_code == 200, saved.text
    item = saved.json()["items"][0]
    for field in ("summary", "motivation", "conflict", "arc", "appeal", "charm", "analysis"):
        assert len(item[field]) == 2500, field
    with pytest.raises(ValidationError):
        CharacterTemplateDraft(name="超长", summary="长" * 2501)


def test_character_template_batch_launches_children_concurrently(novel, monkeypatch):
    import threading

    headers = novel["headers"]["writer"]
    barrier = threading.Barrier(3)

    def fake(role, context, profile=None):
        barrier.wait(timeout=5)
        return CharacterTemplateList(templates=[CharacterTemplateDraft(
            name=context["character"], source="并发书", summary="并发分析结果。")])

    monkeypatch.setattr(agents, "generate", fake)
    response = novel["client"].post(
        "/api/v1/character-templates/analyze/batch/tasks",
        json={"items": [{"character": "并发一"}, {"character": "并发二"}, {"character": "并发三"}]},
        headers=headers)
    assert response.status_code == 202, response.text
    job = _wait_template_job(novel["client"], headers, response.json()["id"])
    assert job["status"] == "completed"
    assert job["result"]["completed_count"] == 3 and job["result"]["failed_count"] == 0
    names = {row["name"] for row in novel["client"].get(
        "/api/v1/character-templates", headers=headers).json()["items"]}
    assert {"并发一", "并发二", "并发三"} <= names


def test_batch_child_retries_then_succeeds(novel, monkeypatch):
    from api import batch_jobs

    monkeypatch.setattr(batch_jobs, "RETRY_DELAY_SECONDS", 0)
    headers = novel["headers"]["writer"]
    calls = []

    def fake(role, context, profile=None):
        calls.append(context["character"])
        if len(calls) < 3:
            raise RuntimeError("模拟网络失败")
        return CharacterTemplateList(templates=[CharacterTemplateDraft(
            name="重试角色", source="重试书", summary="第三次尝试成功。")])

    monkeypatch.setattr(agents, "generate", fake)
    response = novel["client"].post(
        "/api/v1/character-templates/analyze/batch/tasks",
        json={"items": [{"character": "重试角色", "work": "重试书"}]}, headers=headers)
    assert response.status_code == 202, response.text
    job = _wait_template_job(novel["client"], headers, response.json()["id"])
    assert job["status"] == "completed"
    assert job["result"]["completed_count"] == 1 and job["result"]["failed_count"] == 0
    assert len(calls) == 3


def test_batch_child_fails_only_after_three_attempts(novel, monkeypatch):
    from api import batch_jobs

    monkeypatch.setattr(batch_jobs, "RETRY_DELAY_SECONDS", 0)
    headers = novel["headers"]["writer"]
    calls = []

    def fake(role, context, profile=None):
        calls.append(context["character"])
        raise RuntimeError("持续网络失败")

    monkeypatch.setattr(agents, "generate", fake)
    response = novel["client"].post(
        "/api/v1/character-templates/analyze/batch/tasks",
        json={"items": [{"character": "失败角色", "work": "失败书"}]}, headers=headers)
    assert response.status_code == 202, response.text
    job = _wait_template_job(novel["client"], headers, response.json()["id"])
    assert job["status"] == "completed"
    assert job["result"]["completed_count"] == 0 and job["result"]["failed_count"] == 1
    assert len(calls) == 3
    children = novel["client"].get(
        f"/api/v1/generation-jobs/{job['id']}/children", headers=headers).json()["items"]
    assert children and children[0]["status"] == "failed"


def test_single_character_template_task_retries_then_succeeds(novel, monkeypatch):
    from api import batch_jobs

    monkeypatch.setattr(batch_jobs, "RETRY_DELAY_SECONDS", 0)
    headers = novel["headers"]["writer"]
    calls = []

    def fake(role, context, profile=None):
        calls.append(context["character"])
        if len(calls) < 3:
            raise RuntimeError("模拟单任务失败")
        return CharacterTemplateList(templates=[CharacterTemplateDraft(
            name=context["character"], source="单任务书", summary="第三次尝试成功。")])

    monkeypatch.setattr(agents, "generate", fake)
    response = novel["client"].post(
        "/api/v1/character-templates/analyze/tasks",
        json={"character": "单任务角色", "work": "单任务书"}, headers=headers)
    assert response.status_code == 202, response.text
    job = _wait_template_job(novel["client"], headers, response.json()["id"])
    assert job["status"] == "completed"
    assert job["result"]["created"] == 1
    assert len(calls) == 3


def test_character_template_two_layer_classification_and_patch(novel):
    headers = novel["headers"]["writer"]
    client = novel["client"]
    candidate = CharacterTemplateDraft(
        name="分类验证", source="测试书", role_position="核心角色",
        role_functions=["导师·引路人", "盟友·战友"], lead_candidate=False,
        summary="用于验证叙事位置、功能标签与主角候选资格。",
    ).model_dump()
    saved = client.post("/api/v1/character-templates",
                        json={"templates": [candidate]}, headers=headers)
    assert saved.status_code == 200, saved.text
    item = saved.json()["items"][0]
    assert item["role_position"] == "核心角色"
    assert item["role_functions"] == ["导师·引路人", "盟友·战友"]
    assert item["lead_candidate"] is False
    # 旧 category 仍反向兼容：核心角色 + 导师/盟友 → 配角。
    assert item["category"] == "配角"

    updated = client.patch(
        f"/api/v1/character-templates/{item['id']}",
        json={"role_position": "主角", "role_functions": ["男主"], "lead_candidate": True},
        headers=headers)
    assert updated.status_code == 200, updated.text
    body = updated.json()["item"]
    assert body["role_position"] == "主角"
    assert body["role_functions"] == ["男主"]
    assert body["lead_candidate"] is True
    assert body["category"] == "主角"

    romance = client.patch(
        f"/api/v1/character-templates/{item['id']}",
        json={"role_position": "核心角色", "role_functions": ["女主", "红颜·道侣"],
              "lead_candidate": False},
        headers=headers)
    assert romance.status_code == 200
    body = romance.json()["item"]
    assert body["role_position"] == "核心角色"
    assert body["role_functions"] == ["女主", "红颜·道侣"]
    assert body["category"] == "女主"

    invalid_position = client.patch(
        f"/api/v1/character-templates/{item['id']}",
        json={"role_position": "女主"}, headers=headers)
    assert invalid_position.status_code == 422
    invalid_function = client.patch(
        f"/api/v1/character-templates/{item['id']}",
        json={"role_functions": ["不存在的标签"]}, headers=headers)
    assert invalid_function.status_code == 422


def test_character_template_legacy_category_maps_to_new_fields(novel):
    headers = novel["headers"]["writer"]
    candidate = CharacterTemplateDraft(
        name="旧女主分类", source="测试书", category="女主",
        summary="旧客户端按 category 提交的模板。").model_dump()
    saved = novel["client"].post(
        "/api/v1/character-templates", json={"templates": [candidate]}, headers=headers)
    assert saved.status_code == 200, saved.text
    item = saved.json()["items"][0]
    assert item["role_position"] == "核心角色"
    assert item["role_functions"] == ["女主"]
    assert item["lead_candidate"] is False
    assert item["category"] == "女主"
