from sqlalchemy import select

from agents import writing_agents as agents
from api.writing_schemas import WorldDraft, WorldTemplateDraft
from api.novel_tables import tables
from test_character_generation import novel  # noqa: F401 - pytest fixture


def test_world_can_be_generated_from_project_settings(novel, monkeypatch):
    project = novel["project"]
    generated = {}

    def fake_generate(role, context, payload):
        generated.update(context)
        assert role is agents.WORLD_BUILDER
        assert context["project"]["protagonist_goal"] == "守护家乡"
        return WorldDraft(
            title="九州世界观", summary="劫气侵蚀九州的修行世界", era="古代",
            history="三百年雪岭之战后，九州逐渐遗忘旧事。",
            rules="守情道以牵挂为柴，断情道斩尽牵挂。",
            cultures="九州各地对守情与断情的态度不同。",
            template=WorldTemplateDraft(
                target_word_count=500000, core_concept="劫气让人遗忘自我",
                special_feature="守情与断情两条修行路", genre="仙侠", tone="悲怆克制",
                era="雪岭之战后三百年", main_regions="九州、雪岭、渡口",
                civilization_level="古代修行文明", allowed="以牵挂修行守情道",
                forbidden="斩尽牵挂方可断情", power_core="劫气与三柄剑",
                use_conditions="守情道需要真实牵挂", costs="牵挂越重越难割舍",
                failure_consequences="忘记自己后化为苍狗", countermeasures="以剑意锚定自我"),
        )

    monkeypatch.setattr(agents, "generate", fake_generate)
    response = novel["client"].post(
        f"/api/v1/writing/projects/{project}/world/generate",
        json={"instruction": "突出守情道与断情道的冲突"},
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert response.json()["version_no"] == 2
    assert generated["rewrite"] is True
    with novel["engine"].begin() as connection:
        worlds = connection.execute(select(tables["novel_world"]).where(
            tables["novel_world"].c.project_id == project).order_by(
            tables["novel_world"].c.version_no)).mappings().all()
    assert [row["is_current"] for row in worlds] == [False, True]
    assert worlds[-1]["title"] == "九州世界观"


def test_world_generation_can_run_in_task_center(novel, monkeypatch):
    project, client, headers = novel["project"], novel["client"], novel["headers"]["writer"]

    def fake_generate(role, context, payload):
        return WorldDraft(title="任务世界观", summary="后台生成的世界观", era="古代",
                          history="", rules="", cultures="",
                          template=WorldTemplateDraft(target_word_count=500000))

    monkeypatch.setattr(agents, "generate", fake_generate)
    response = client.post(f"/api/v1/writing/projects/{project}/world/generate/tasks",
                           json={"instruction": "补全世界规则"}, headers=headers)
    assert response.status_code == 202, response.text
    job = response.json()
    import time
    detail = None
    for _ in range(100):
        detail = client.get(f"/api/v1/generation-jobs/{job['id']}", headers=headers).json()
        if detail["status"] != "running":
            break
        time.sleep(0.02)
    assert detail["status"] == "completed", detail
    assert detail["request"]["project_id"] == project
    assert detail["result"]["title"] == "任务世界观"
