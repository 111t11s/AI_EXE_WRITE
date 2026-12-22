"""新建小说·宏观三阶段剧情骨架：结构校验与阶段审查回执。"""

from types import SimpleNamespace

import pytest

from api.plot_skeleton_audit import validate_plot_skeleton_audit, validate_plot_skeleton_shape
from api.writing_schemas import CreationPlotSkeleton


def _node(size, title):
    return {
        "size": size,
        "title": title,
        "summary": "主角为了目标推进剧情并付出代价",
        "goal": "完成当前阶段目标",
        "obstacle": "来自对手与资源的阻力",
        "cost": "失去筹码或关系",
        "relationship_change": "关系发生不可逆变化",
        "foreshadowing": "埋下或回收关键伏笔",
    }


def _skeleton():
    return CreationPlotSkeleton.model_validate({
        "phases": [
            {"phase": "前期", "goal": "建立世界认知", "nodes": [_node("小", "了解世界"), _node("大", "实力成长")]},
            {"phase": "中期", "goal": "扩大冲突", "nodes": [_node("小", "新地图"), _node("大", "中期反转")]},
            {"phase": "后期", "goal": "走向决战", "nodes": [_node("小", "紧张升级"), _node("大", "最终决战")]},
        ],
        "ending": {
            "final_battle": "最终决战",
            "result": "战果与代价",
            "foreshadowing_resolution": "回收核心伏笔",
            "new_balance": "建立新平衡",
        },
        "summary": "三阶段剧情骨架",
        "key_points": ["前期建立", "中期反转", "后期决战"],
    })


def _finding(**overrides):
    values = {
        "category": "ending", "severity": "fix", "title": "结局缺少收束",
        "detail": "最终决战直接结束，没有战果与代价", "phase": "后期",
        "node_titles": ["最终决战"], "suggestion": "补充战果、代价和伏笔回收",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_plot_skeleton_shape_requires_phase_order_and_small_large():
    skeleton = _skeleton()
    validate_plot_skeleton_shape(skeleton)

    skeleton.phases[0], skeleton.phases[1] = skeleton.phases[1], skeleton.phases[0]
    with pytest.raises(ValueError, match="前期、中期、后期"):
        validate_plot_skeleton_shape(skeleton)

    skeleton = _skeleton()
    skeleton.phases[0].nodes = [node for node in skeleton.phases[0].nodes if node.size == "小"]
    with pytest.raises(ValueError, match="小"):
        validate_plot_skeleton_shape(skeleton)


def test_plot_skeleton_audit_marks_only_affected_phase():
    report = SimpleNamespace(
        summary="后期收束不足",
        findings=[
            _finding(),
            _finding(category="node_content", severity="advise", title="前期可更具体",
                     detail="节点目标可以更明确", phase="前期"),
        ],
    )
    receipt = validate_plot_skeleton_audit(report, {}, _skeleton())
    assert receipt["verdict"] == "needs_revision"
    assert receipt["phase_verdicts"] == {
        "前期": "pass", "中期": "pass", "后期": "needs_revision",
    }
    assert receipt["skeleton_hash"]
    assert "已忽略" not in " ".join(receipt["limitations"])


def test_plot_skeleton_audit_passes_when_only_advice_or_clean():
    report = SimpleNamespace(
        summary="通过",
        findings=[_finding(severity="advise", title="建议", phase="前期")],
    )
    receipt = validate_plot_skeleton_audit(report, {}, _skeleton())
    assert receipt["verdict"] == "pass"
    assert receipt["phase_verdicts"] == {"前期": "pass", "中期": "pass", "后期": "pass"}

    clean = validate_plot_skeleton_audit(SimpleNamespace(summary="通过", findings=[]), {}, _skeleton())
    assert clean["verdict"] == "pass"
