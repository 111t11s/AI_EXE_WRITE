"""剧情模板库：分析、保存、列表与删除。"""

import pytest
from pydantic import ValidationError

from agents import writing_agents as agents
from api.writing_schemas import (PlotTemplateDraft, PlotTemplateList, PlotTemplateNode,
                                 StoryArc, StoryPromise, StoryThread)
from test_character_generation import novel  # noqa: F401 - pytest fixture


def test_plot_template_analyze_save_list_delete(novel, monkeypatch):
    template = PlotTemplateDraft(
        name="斗破苍穹", source="斗破苍穹", genre="玄幻",
        plot_scope="阶段篇章", plot_functions=["团队组建", "公开立威", "赛事夺魁"],
        applicable_stages=["前期", "中期"], conflict_scale="组织",
        expected_words_min=300000, expected_words_max=500000,
        expected_words_basis="按 9 个关键节点、宗门对抗与大赛三轮估算，约 100—160 章。",
        summary="少年被退婚后重新修炼，卷入宗门与魂殿的冲突。",
        initiation="纳兰嫣然退婚，萧炎立下三年之约。",
        progression="药老指导修炼，收异火，闯宗门与帝国。",
        ending="击败魂殿，成为炎帝。",
        foreshadowing="药老残魂、三年之约与异火收集在前期埋设，魂殿决战时集中揭示。",
        connections="退婚把个人冲突接入宗门与魂殿；三年之约为中期升级提供目标；结局为续作留下更高层空间。",
        conflict_construction="个人退婚冲突升级为宗门对抗，最终扩大到魂殿与大陆存亡。",
        faction_analysis=[{"name": "云岚宗", "role": "敌对", "goal": "压制萧家",
                           "function": "承担中期宗门压迫", "plot_use": "作为三年之约和宗门对抗的对手"}],
        cast_analysis={"summary": "主角 1 人，核心角色 2 人，阶段配角若干",
                       "groups": [{"role": "主角", "count": "1", "function": "承担成长线",
                                   "plot_use": "贯穿三阶段"}]},
        usage_advice="适合放在前期建立退婚冲突，中期承接宗门对抗；不要照搬异火收集顺序。",
        analysis="冲突从个人尊严升级到大陆存亡，代价从名声变成生死。",
        nodes=[
            PlotTemplateNode(id="n1", phase="发起", title="退婚", summary="纳兰嫣然上门退婚。", character_motives="萧炎要保住尊严。",
                             node_function="开局建置", goal="保住尊严", chapter_span="1-3", thread_ids=["t1"]),
            PlotTemplateNode(id="n2", phase="推进", title="药老苏醒", summary="戒指中的药老开始指导修炼。", character_motives="药老要恢复灵魂，萧炎要变强。",
                             node_function="试炼成长", goal="变强", thread_ids=["t1"]),
            PlotTemplateNode(id="n3", phase="转折", title="三年之约", summary="萧炎在约战中证明自己。", character_motives="萧炎要兑现承诺。",
                             node_function="公开立威", goal="兑现承诺", thread_ids=["t1"]),
            PlotTemplateNode(id="n4", phase="高潮", title="魂殿决战", summary="正邪双方围绕异火决战。", character_motives="萧炎要保护亲友与大陆。",
                             node_function="高潮决战", goal="保护亲友", thread_ids=["t1"]),
            PlotTemplateNode(id="n5", phase="结局", title="炎帝", summary="萧炎登临斗帝。", character_motives="萧炎要结束旧秩序。",
                             node_function="收束余波", goal="结束旧秩序", thread_ids=["t1"]),
        ],
        story_threads=[StoryThread(id="t1", type="主线", name="三年之约",
                                   goal="证明自己并保护家族")],
        arcs=[StoryArc(id="a1", title="退婚与三年之约", goal="洗刷退婚之辱",
                       node_ids=["n1", "n2", "n3"])],
        promise=StoryPromise(type="升级", text="少年从废柴到炎帝",
                             core_question="异火与魂殿的真相", payoff_rhythm="三年之约与宗门大战"))
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: PlotTemplateList(templates=[template]))
    response = novel["client"].post(
        "/api/v1/plot-templates/analyze",
        json={"novel": "斗破苍穹", "plot_info": "退婚、药老、三年之约、魂殿", "genre": "玄幻"},
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    candidate = response.json()["templates"][0]
    assert candidate["nodes"][0]["phase"] == "发起"

    saved = novel["client"].post("/api/v1/plot-templates",
                                 json={"templates": [candidate]},
                                 headers=novel["headers"]["writer"])
    assert saved.status_code == 200, saved.text
    item = saved.json()["items"][0]
    assert item["nodes"][-1]["phase"] == "结局"
    assert item["nodes"][0]["node_function"] == "开局建置"
    assert item["story_threads"][0]["id"] == "t1"
    assert item["arcs"][0]["node_ids"] == ["n1", "n2", "n3"]
    assert item["promise"]["type"] == "升级"
    assert item["foreshadowing"].startswith("药老残魂")
    assert item["connections"].startswith("退婚")
    assert item["conflict_construction"].startswith("个人退婚")
    assert item["faction_analysis"][0]["name"] == "云岚宗"
    assert item["cast_analysis"]["groups"][0]["role"] == "主角"
    assert item["usage_advice"].startswith("适合")
    assert item["plot_scope"] == "阶段篇章"
    assert item["plot_functions"] == ["团队组建", "公开立威", "赛事夺魁"]
    assert item["applicable_stages"] == ["前期", "中期"]
    assert item["conflict_scale"] == "组织"
    assert item["expected_words_min"] == 300000
    assert item["expected_words_max"] == 500000
    assert item["expected_words_basis"].startswith("按 9 个关键节点")

    listed = novel["client"].get("/api/v1/plot-templates", headers=novel["headers"]["writer"])
    assert any(row["name"] == "斗破苍穹" for row in listed.json()["items"])

    removed = novel["client"].delete(f"/api/v1/plot-templates/{item['id']}",
                                     headers=novel["headers"]["writer"])
    assert removed.status_code == 204


def test_plot_template_normalizes_same_name_and_source(novel, monkeypatch):
    template = PlotTemplateDraft(
        name="归一剧情", source="测试书", genre="玄幻", summary="第一版。",
        initiation="起", progression="推", ending="结", analysis="分析",
        nodes=[PlotTemplateNode(phase="发起", title="起", summary="开始"),
               PlotTemplateNode(phase="推进", title="推", summary="推进"),
               PlotTemplateNode(phase="高潮", title="高", summary="高潮"),
               PlotTemplateNode(phase="结局", title="结", summary="结局")])
    first = novel["client"].post("/api/v1/plot-templates",
                                 json={"templates": [template.model_dump()]},
                                 headers=novel["headers"]["writer"]).json()
    assert first["created"] == 1 and first["updated"] == 0
    second = novel["client"].post("/api/v1/plot-templates",
                                  json={"templates": [dict(template.model_dump(), summary="第二版。")]},
                                  headers=novel["headers"]["writer"]).json()
    assert second["created"] == 0 and second["updated"] == 1
    assert next(item for item in second["items"] if item["name"] == "归一剧情")["summary"] == "第二版。"


def test_plot_template_analyze_keeps_only_complete_plot(novel, monkeypatch):
    complete = _plot_template(name="完整剧情")
    opening = _plot_template(name="开头模板").model_copy(update={"template_type": "开头模板"})
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: PlotTemplateList(templates=[complete, opening]))
    response = novel["client"].post(
        "/api/v1/plot-templates/analyze",
        json={"novel": "测试书", "plot_info": "完整剧情与开头钩子"},
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    templates = response.json()["templates"]
    assert [item["name"] for item in templates] == ["完整剧情"]
    assert templates[0]["template_type"] == "完整剧情"


def test_plot_template_analyze_supports_requested_type_and_lists_non_complete(novel, monkeypatch):
    headers = novel["headers"]["writer"]
    opening = _plot_template(name="退婚开局").model_copy(update={"template_type": "开头模板"})
    monkeypatch.setattr(agents, "generate",
                        lambda *args, **kwargs: PlotTemplateList(templates=[opening]))
    response = novel["client"].post(
        "/api/v1/plot-templates/analyze",
        json={"novel": "斗破苍穹", "plot_info": "退婚开局", "template_type": "开头模板"},
        headers=headers)
    assert response.status_code == 200, response.text
    template = response.json()["templates"][0]
    assert template["name"] == "退婚开局"
    assert template["template_type"] == "开头模板"

    saved = novel["client"].post(
        "/api/v1/plot-templates",
        json={"templates": [template]}, headers=headers)
    assert saved.status_code == 200, saved.text
    listed = novel["client"].get("/api/v1/plot-templates", headers=headers).json()["items"]
    assert any(row["name"] == "退婚开局" and row["template_type"] == "开头模板" for row in listed)


def _wait_plot_job(client, headers, job_id):
    events = client.get(f"/api/v1/generation-jobs/{job_id}/events", headers=headers)
    assert "event: result" in events.text and "event: error" not in events.text, events.text
    return client.get(f"/api/v1/generation-jobs/{job_id}", headers=headers).json()


def _plot_template(name="斗破苍穹", source="模型来源"):
    return PlotTemplateDraft(
        name=name, source=source, genre="玄幻", summary="剧情概括。",
        initiation="起点。", progression="推进。", ending="结局。", analysis="分析。",
        nodes=[
            PlotTemplateNode(phase="发起", title="起", summary="开始"),
            PlotTemplateNode(phase="推进", title="推", summary="推进"),
            PlotTemplateNode(phase="转折", title="转", summary="转折"),
            PlotTemplateNode(phase="高潮", title="高", summary="高潮"),
            PlotTemplateNode(phase="结局", title="结", summary="结局"),
        ])


def test_plot_template_expected_words_range():
    data = _plot_template().model_dump()
    data["expected_words_min"] = 500000
    data["expected_words_max"] = 300000
    with pytest.raises(ValidationError, match="expected_words_min"):
        PlotTemplateDraft.model_validate(data)


def test_plot_template_analysis_task_autosaves(novel, monkeypatch):
    headers = novel["headers"]["writer"]
    monkeypatch.setattr(agents, "generate",
                        lambda *args, **kwargs: PlotTemplateList(templates=[_plot_template()]))
    response = novel["client"].post(
        "/api/v1/plot-templates/analyze/tasks",
        json={"novel": "斗破苍穹", "plot_info": "退婚、药老、三年之约", "genre": "玄幻",
              "source": "斗破苍穹 / 剧情分析"}, headers=headers)
    assert response.status_code == 202, response.text
    job = _wait_plot_job(novel["client"], headers, response.json()["id"])
    assert job["kind"] == "plot_template" and job["status"] == "completed"
    assert job["result"]["created"] == 1
    listed = novel["client"].get("/api/v1/plot-templates", headers=headers).json()["items"]
    saved = next(row for row in listed if row["name"] == "斗破苍穹")
    assert saved["source"] == "斗破苍穹 / 剧情分析"
    assert saved["nodes"][0]["phase"] == "发起"
    tasks = novel["client"].get(
        "/api/v1/generation-jobs?category=templates", headers=headers).json()
    assert any(row["id"] == job["id"] for row in tasks["items"])


def test_plot_template_batch_splits_child_tasks(novel, monkeypatch):
    headers = novel["headers"]["writer"]
    monkeypatch.setattr(
        agents, "generate",
        lambda role, context, profile=None: PlotTemplateList(
            templates=[_plot_template(name=context["novel"], source=context["novel"] + "来源")]))
    response = novel["client"].post(
        "/api/v1/plot-templates/analyze/batch/tasks",
        json={"items": [{"novel": "书甲", "genre": "玄幻"},
                        {"novel": "书乙", "plot_info": "关键冲突", "source": "指定来源"}]},
        headers=headers)
    assert response.status_code == 202, response.text
    job = _wait_plot_job(novel["client"], headers, response.json()["id"])
    assert job["kind"] == "plot_template_batch" and job["status"] == "completed"
    assert job["result"]["completed_count"] == 2 and job["result"]["failed_count"] == 0
    children = novel["client"].get(
        f"/api/v1/generation-jobs/{job['id']}/children", headers=headers).json()["items"]
    assert [row["kind"] for row in children] == ["plot_template", "plot_template"]
    listed = novel["client"].get("/api/v1/plot-templates", headers=headers).json()["items"]
    by_name = {row["name"]: row for row in listed}
    assert by_name["书甲"]["source"] == "书甲来源"
    assert by_name["书乙"]["source"] == "指定来源"


def test_plot_template_batch_accepts_template_type(novel, monkeypatch):
    headers = novel["headers"]["writer"]
    monkeypatch.setattr(
        agents, "generate",
        lambda role, context, profile=None: PlotTemplateList(
            templates=[_plot_template(
                name=context["novel"], source=context["novel"] + "来源",
            ).model_copy(update={"template_type": context.get("template_type", "完整剧情")})]))
    response = novel["client"].post(
        "/api/v1/plot-templates/analyze/batch/tasks",
        json={"items": [{"novel": "过渡书", "template_type": "过渡模板"}]},
        headers=headers)
    assert response.status_code == 202, response.text
    job = _wait_plot_job(novel["client"], headers, response.json()["id"])
    assert job["result"]["completed_count"] == 1 and job["result"]["failed_count"] == 0
    listed = novel["client"].get("/api/v1/plot-templates", headers=headers).json()["items"]
    assert any(row["name"] == "过渡书" and row["template_type"] == "过渡模板" for row in listed)


def test_plot_template_batch_launches_children_concurrently(novel, monkeypatch):
    import threading

    headers = novel["headers"]["writer"]
    barrier = threading.Barrier(2)

    def fake(role, context, profile=None):
        barrier.wait(timeout=5)
        return PlotTemplateList(templates=[_plot_template(
            name=context["novel"], source=context["novel"] + "来源")])

    monkeypatch.setattr(agents, "generate", fake)
    response = novel["client"].post(
        "/api/v1/plot-templates/analyze/batch/tasks",
        json={"items": [{"novel": "并发书甲"}, {"novel": "并发书乙"}]},
        headers=headers)
    assert response.status_code == 202, response.text
    job = _wait_plot_job(novel["client"], headers, response.json()["id"])
    assert job["status"] == "completed"
    assert job["result"]["completed_count"] == 2 and job["result"]["failed_count"] == 0
