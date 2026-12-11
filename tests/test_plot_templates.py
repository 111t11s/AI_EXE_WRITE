"""剧情模板库：分析、保存、列表与删除。"""

from agents import writing_agents as agents
from api.writing_schemas import PlotTemplateDraft, PlotTemplateList, PlotTemplateNode
from test_character_generation import novel  # noqa: F401 - pytest fixture


def test_plot_template_analyze_save_list_delete(novel, monkeypatch):
    template = PlotTemplateDraft(
        name="斗破苍穹", source="斗破苍穹", genre="玄幻",
        summary="少年被退婚后重新修炼，卷入宗门与魂殿的冲突。",
        initiation="纳兰嫣然退婚，萧炎立下三年之约。",
        progression="药老指导修炼，收异火，闯宗门与帝国。",
        ending="击败魂殿，成为炎帝。",
        analysis="冲突从个人尊严升级到大陆存亡，代价从名声变成生死。",
        nodes=[
            PlotTemplateNode(phase="发起", title="退婚", summary="纳兰嫣然上门退婚。", character_motives="萧炎要保住尊严。"),
            PlotTemplateNode(phase="推进", title="药老苏醒", summary="戒指中的药老开始指导修炼。", character_motives="药老要恢复灵魂，萧炎要变强。"),
            PlotTemplateNode(phase="转折", title="三年之约", summary="萧炎在约战中证明自己。", character_motives="萧炎要兑现承诺。"),
            PlotTemplateNode(phase="高潮", title="魂殿决战", summary="正邪双方围绕异火决战。", character_motives="萧炎要保护亲友与大陆。"),
            PlotTemplateNode(phase="结局", title="炎帝", summary="萧炎登临斗帝。", character_motives="萧炎要结束旧秩序。"),
        ])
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

    listed = novel["client"].get("/api/v1/plot-templates", headers=novel["headers"]["writer"])
    assert any(row["name"] == "斗破苍穹" for row in listed.json()["items"])

    removed = novel["client"].delete(f"/api/v1/plot-templates/{item['id']}",
                                     headers=novel["headers"]["writer"])
    assert removed.status_code == 204
