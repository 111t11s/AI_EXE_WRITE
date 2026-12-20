"""新建小说·大纲结构原创性检查：校验引文并汇总模型审查结果。"""

import hashlib
import json

PROJECT_FIELDS = ("title", "genre", "styles", "tags", "audience", "perspective", "words", "ratio",
                  "requirements", "outline_mode", "outline_notes")
OUTLINE_ROOT_SOURCES = {"大纲", "outline", "整条大纲", "大纲全文"}
PROJECT_SOURCES = {"作品基础", "project"}


def _text(value) -> str:
    if isinstance(value, (list, tuple)):
        return "；".join(str(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return str(value or "")


def _flatten(value) -> list[str]:
    if isinstance(value, dict):
        return [text for item in value.values() for text in _flatten(item)]
    if isinstance(value, (list, tuple)):
        return [text for item in value for text in _flatten(item)]
    text = str(value or "")
    return [text] if text else []


def _normalize_source(value) -> str:
    return str(value or "").strip().strip("《》").replace("模板：", "").replace("模板:", "").strip()


def outline_hash(flow) -> str:
    payload = flow.model_dump(mode="json") if hasattr(flow, "model_dump") else flow
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _outline_maps(flow: dict) -> dict[str, list[str]]:
    mapping: dict[str, list[str]] = {}
    full = _flatten(flow)
    for key in OUTLINE_ROOT_SOURCES:
        mapping[key] = full

    def add(label, value, include_children=False):
        label = str(label or "").strip()
        if not label:
            return
        parts = _flatten(value)
        mapping.setdefault(label, []).extend(parts)

    add(flow.get("start", {}).get("title"), flow.get("start", {}))
    add(flow.get("end", {}).get("title"), flow.get("end", {}))
    for volume in flow.get("volumes") or []:
        add(volume.get("title"), volume, include_children=True)
        for child in volume.get("children") or []:
            add(child.get("title"), child)
    mapping.setdefault("开始节点", _flatten(flow.get("start", {})))
    mapping.setdefault("结束节点", _flatten(flow.get("end", {})))
    return mapping


def _template_maps(reference_templates) -> dict[str, list[str]]:
    mapping: dict[str, list[str]] = {}
    for item in reference_templates or []:
        if not isinstance(item, dict):
            continue
        name = _normalize_source(item.get("name"))
        if not name:
            continue
        mapping.setdefault(name, []).extend(_flatten(item))
    return mapping


def _evidence_kind(evidence, outline_map, template_map, request_data):
    source_raw = str(evidence.source or "").strip()
    source = _normalize_source(source_raw)
    quote = str(evidence.quote or "").strip()
    if not quote:
        return None
    if source_raw in OUTLINE_ROOT_SOURCES or source in OUTLINE_ROOT_SOURCES:
        return "outline" if quote in "；".join(outline_map.get("大纲", [])) else None
    if source in outline_map and quote in "；".join(outline_map[source]):
        return "outline"
    if source in template_map and quote in "；".join(template_map[source]):
        return "template"
    if source_raw in PROJECT_SOURCES or source in PROJECT_SOURCES:
        field = str(evidence.field or "").strip()
        if field in PROJECT_FIELDS and quote in _text(request_data.get(field)):
            return "project"
        basics = {key: request_data.get(key) for key in PROJECT_FIELDS}
        if any(quote in text for text in _flatten(basics)):
            return "project"
    return None


def validate_outline_audit(report, request_data: dict, flow, reference_templates) -> dict:
    """丢弃无法逐字核验或缺少模板/大纲双侧引文的结论，返回审查回执。"""
    flow_dict = flow.model_dump(mode="json") if hasattr(flow, "model_dump") else flow
    outline_map = _outline_maps(flow_dict)
    template_map = _template_maps(reference_templates)
    valid, seen, dropped, ignored_evidence = [], set(), 0, 0
    for item in report.findings:
        evidence = []
        kinds = set()
        for entry in item.evidence:
            kind = _evidence_kind(entry, outline_map, template_map, request_data)
            if kind:
                evidence.append(entry.model_dump())
                kinds.add(kind)
            else:
                ignored_evidence += 1
        # 结构复刻结论必须同时引到模板与大纲（或作品基础）；否则证据不足。
        if not evidence or "template" not in kinds or not ({"outline", "project"} & kinds):
            dropped += 1
            continue
        key = (item.category, item.severity, item.title.strip().casefold(),
               tuple(sorted(name.strip() for name in item.template_refs if name.strip())))
        if key in seen:
            continue
        seen.add(key)
        valid.append({
            "category": item.category,
            "severity": item.severity,
            "title": item.title.strip(),
            "detail": item.detail.strip(),
            "template_refs": [name.strip() for name in item.template_refs if name.strip()][:12],
            "node_titles": [name.strip() for name in item.node_titles if name.strip()][:12],
            "evidence": evidence,
            "suggestion": item.suggestion.strip(),
        })
    order = {"name_swap": 0, "opening_hook": 1, "golden_finger": 2, "character_function": 3,
             "faction_antagonist": 4, "escalation_route": 5, "ending": 6, "world_fusion": 7}
    valid.sort(key=lambda item: (0 if item["severity"] == "fix" else 1,
                                 order.get(item["category"], 9)))
    limitations = []
    if dropped:
        limitations.append(f"已忽略 {dropped} 条证据不足或缺少模板/大纲双边引文的结构审查结论")
    if ignored_evidence and not dropped:
        limitations.append(f"有 {ignored_evidence} 条引文无法核验，已从对应结论中移除")
    verdict = "needs_revision" if any(item["severity"] == "fix" for item in valid) else "pass"
    return {
        "verdict": verdict,
        "summary": report.summary.strip(),
        "findings": valid[:60],
        "limitations": limitations,
        "outline_hash": outline_hash(flow_dict),
    }
