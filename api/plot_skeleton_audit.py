"""新建小说·宏观剧情骨架的形状校验与阶段审查回执。"""

import hashlib
import json

SKELETON_PHASES = ("前期", "中期", "后期")


def plot_skeleton_hash(skeleton) -> str:
    payload = skeleton.model_dump(mode="json") if hasattr(skeleton, "model_dump") else skeleton
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def validate_plot_skeleton_shape(skeleton, context=None) -> None:
    """三阶段骨架必须按前期→中期→后期排列，且每段都有小/大节点。"""
    phases = [item.phase for item in skeleton.phases]
    if phases != list(SKELETON_PHASES):
        raise ValueError("剧情骨架必须按「前期、中期、后期」三个阶段依次排列")
    for phase in skeleton.phases:
        sizes = {node.size for node in phase.nodes}
        if "小" not in sizes or "大" not in sizes:
            raise ValueError(f"{phase.phase}阶段至少需要一个「小」节点和一个「大」节点")
        if not phase.nodes:
            raise ValueError(f"{phase.phase}阶段不能没有剧情节点")


def validate_plot_skeleton_audit(report, request_data: dict, skeleton) -> dict:
    """汇总模型审查结论，按阶段给出通过/返工状态。"""
    findings = []
    seen = set()
    for item in report.findings:
        key = (item.category, item.severity, item.title.strip().casefold(), item.phase)
        if key in seen:
            continue
        seen.add(key)
        findings.append({
            "category": item.category,
            "severity": item.severity,
            "title": item.title.strip(),
            "detail": item.detail.strip(),
            "phase": item.phase,
            "node_titles": [name.strip() for name in item.node_titles if name.strip()][:12],
            "suggestion": item.suggestion.strip(),
        })
    order = {"phase_structure": 0, "node_content": 1, "character_line": 2, "foreshadowing": 3,
             "faction_antagonist": 4, "ending": 5, "template_originality": 6, "world_fusion": 7}
    findings.sort(key=lambda item: (0 if item["severity"] == "fix" else 1,
                                    order.get(item["category"], 9)))
    phase_verdicts = {}
    for phase_name in SKELETON_PHASES:
        fixes = [item for item in findings
                 if item["severity"] == "fix" and item["phase"] in (phase_name, "整体")]
        phase_verdicts[phase_name] = "needs_revision" if fixes else "pass"
    verdict = "needs_revision" if any(item["severity"] == "fix" for item in findings) else "pass"
    limitations = []
    if not findings:
        limitations.append("结构审查未发现必须修正项；建议项可自行取舍。")
    return {
        "verdict": verdict,
        "summary": report.summary.strip(),
        "findings": findings[:60],
        "limitations": limitations,
        "skeleton_hash": plot_skeleton_hash(skeleton),
        "phase_verdicts": phase_verdicts,
    }
