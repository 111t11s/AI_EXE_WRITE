from api.plot_skeleton_audit import validate_plot_skeleton_shape
from api.writing_schemas import (
    ChapterPlanScene, CreationPlotSkeleton, CreationPlotSkeletonEnding,
    CreationPlotSkeletonNode, CreationPlotSkeletonPhase, PlotTemplateDraft,
    PlotTemplateNode, StoryArc, StoryPromise, StoryThread,
)


def _ending():
    return CreationPlotSkeletonEnding(
        final_battle="最终决战", result="主角付出代价取胜",
        foreshadowing_resolution="旧伏笔回收", new_balance="新秩序建立")


def test_plot_granularity_arcs_threads_and_nodes():
    thread = StoryThread(
        id="t1", type="主线", name="查清灵脉真相", goal="查明真相",
        start_node="n1", active_nodes=["n1", "n2"], current_state="线索初现")
    arc = StoryArc(
        id="a1", title="旧城听证", goal="公开证据", entry_state="被通缉",
        exit_state="成为证人", main_obstacle="顾执礼反咬", escalation="证据反转",
        turning_point="证人指认", reward="获得中立档案", cost="失去退路",
        thread_ids=["t1"], node_ids=["n1", "n2"])
    nodes = [
        CreationPlotSkeletonNode(
            id="n1", size="小", title="取证", summary="主角取得证据",
            goal="拿到证据", obstacle="守卫", cost="负伤",
            relationship_change="同伴信任", foreshadowing="留下线索",
            node_function="试炼成长", chapter_span="3-5", thread_ids=["t1"],
            arc_id="a1", turn="证据出现", result="暂时脱身"),
        CreationPlotSkeletonNode(
            id="n2", size="大", title="听证", summary="主角公开证据",
            goal="公开证据", obstacle="对手反咬", cost="失去退路",
            relationship_change="关系反转", foreshadowing="证人出现",
            node_function="公开立威", chapter_span="2-3", thread_ids=["t1"],
            arc_id="a1", turn="证人指认", result="成为证人"),
    ]
    skeleton = CreationPlotSkeleton(
        phases=[
            CreationPlotSkeletonPhase(phase="前期", goal="求生", nodes=nodes, arcs=[arc]),
            CreationPlotSkeletonPhase(phase="中期", goal="壮大", nodes=[
                node.model_copy(update={"id": f"m{i + 1}", "arc_id": ""})
                for i, node in enumerate(nodes)]),
            CreationPlotSkeletonPhase(phase="后期", goal="终局", nodes=[
                node.model_copy(update={"id": f"l{i + 1}", "arc_id": ""})
                for i, node in enumerate(nodes)]),
        ],
        ending=_ending(), story_threads=[thread],
        promise=StoryPromise(type="解谜", text="查清灵脉真相",
                             core_question="灵脉为何会呼吸", payoff_rhythm="听证反转与最终决战"))
    validate_plot_skeleton_shape(skeleton)
    assert skeleton.phases[0].arcs[0].node_ids == ["n1", "n2"]
    assert skeleton.story_threads[0].active_nodes == ["n1", "n2"]
    assert skeleton.promise.core_question == "灵脉为何会呼吸"


def test_plot_template_and_scene_accept_granularity_fields():
    nodes = [
        PlotTemplateNode(
            id=f"n{i}", phase="发起" if i == 0 else "推进", title=f"节点{i}",
            summary="节点摘要", goal="目标", obstacle="阻力", cost="代价",
            turn="转折", result="结果", information_change="信息变化",
            relationship_change="关系变化", chapter_span="3-5", thread_ids=["t1"])
        for i in range(4)
    ]
    template = PlotTemplateDraft(
        name="粒度测试", summary="摘要", initiation="起", progression="推", ending="结",
        story_threads=[StoryThread(id="t1", name="主线", goal="目标")],
        arcs=[StoryArc(id="a1", title="篇章", node_ids=["n0", "n1"])],
        nodes=nodes)
    assert template.arcs[0].id == "a1"

    scene = ChapterPlanScene(
        name="听证", scene_goal="公开证据", opposing_force="顾执礼",
        information_gap="测仪读数隐藏追踪", scene_turn="证据反转",
        scene_exit="主角成为证人",
        beats=[{"beat_type": "揭秘", "who": "叶小满", "information": "数据是信标"}])
    assert scene.beats[0].information == "数据是信标"
