"""新建小说·势力体系检查的确定性预检、证据校验与汇总。"""

import hashlib
import json

FACTION_FIELDS = ("name", "template_source", "alignment", "behavior", "power_rank", "base_power",
                  "special_power", "special_limit", "goal", "resources", "conflict", "relation")
PROJECT_FIELDS = ("title", "genre", "styles", "tags", "audience", "perspective", "words", "ratio",
                  "requirements", "outline_mode", "outline_notes")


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


def _evidence(source: str, field: str, quote: str) -> dict:
    return {"source": source, "field": field, "quote": quote or "（字段为空）"}


def factions_hash(factions) -> str:
    payload = [faction.model_dump(mode="json") for faction in
               sorted(factions, key=lambda item: (item.name or "", item.template_source or ""))]
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def precheck_factions(factions) -> list[dict]:
    """结构化字段缺失/重复等不需要调用模型的硬性检查。"""
    findings = []
    counts = {}
    for faction in factions:
        name = (faction.name or "").strip()
        if name:
            counts[name] = counts.get(name, 0) + 1
    for name, count in counts.items():
        if count > 1:
            findings.append({
                "category": "basic_power", "severity": "fix", "title": "势力名称重复",
                "detail": f"存在 {count} 个同名势力「{name}」，无法区分势力档案与关系。",
                "factions": [name], "evidence": [_evidence(name, "name", name)],
                "suggestion": "为势力改用不重复的名称，或合并重复势力。",
            })
    for faction in factions:
        name = (faction.name or "").strip() or "未命名势力"

        def missing(field, title, detail, suggestion, category="basic_power"):
            findings.append({
                "category": category, "severity": "fix", "title": title,
                "detail": detail, "factions": [name],
                "evidence": [_evidence(name, field, "")],
                "suggestion": suggestion,
            })

        if not (faction.alignment or "").strip():
            missing("alignment", "缺少势力立场",
                    f"势力「{name}」没有填写立场，无法判断行为与阵营是否一致。",
                    "从绝对正义、结果正义、中立、利己之恶、绝对邪恶中选择一个立场。",
                    "alignment_behavior")
        if not (faction.power_rank or "").strip():
            missing("power_rank", "缺少力量梯队定位",
                    f"势力「{name}」没有填写力量梯队，无法横向比较各势力的基础力量。",
                    "按本书统一的尺度填写力量梯队（如顶级/一流/二流/三流）。")
        if not (faction.base_power or "").strip():
            missing("base_power", "缺少基础力量说明",
                    f"势力「{name}」没有填写基础力量来源与规模。",
                    "写明人数、军队、常规战力、地盘、资源或财富等基础力量。")
        if not (faction.special_power or "").strip():
            missing("special_power", "缺少特殊力量说明",
                    f"势力「{name}」没有填写特殊力量或底牌；若确实没有特殊力量，也应明确写“无”。",
                    "补充特殊力量/底牌；没有特殊力量时填写“无”。", "special_power")
        if (faction.special_power or "").strip() not in ("", "无") and not (faction.special_limit or "").strip():
            missing("special_limit", "特殊力量缺少代价或限制",
                    f"势力「{name}」的特殊力量没有写明代价、使用条件、限制或反制方式。",
                    "在 special_limit 中写清代价、限制、使用条件或反制方式。", "special_power")
    return findings


def _evidence_valid(evidence, faction_map, request_data) -> bool:
    source = (evidence.source or "").strip()
    field = (evidence.field or "").strip()
    quote = (evidence.quote or "").strip()
    if not quote:
        return False
    if source in faction_map:
        if field not in FACTION_FIELDS:
            return False
        faction = faction_map[source]
        return quote in _text(getattr(faction, field, ""))
    if source in {"世界观模板", "world_template", "world"}:
        templates = request_data.get("selected_templates") or []
        for template in templates:
            if isinstance(template, dict) and field in template and quote in _text(template.get(field)):
                return True
        return any(quote in text for template in templates if isinstance(template, dict)
                   for text in _flatten(template))
    if source in {"作品基础", "project"}:
        if field in PROJECT_FIELDS and quote in _text(request_data.get(field)):
            return True
        basics = {key: request_data.get(key) for key in PROJECT_FIELDS}
        return any(quote in text for text in _flatten(basics))
    return False


def validate_faction_audit(report, request_data: dict, factions) -> dict:
    """校验模型返回的检查结论并补充确定性预检，返回可下发的回执。"""
    faction_map = {(faction.name or "").strip(): faction for faction in factions if (faction.name or "").strip()}
    valid, seen, dropped, ignored_evidence = [], set(), 0, 0
    for item in report.findings:
        evidence = []
        for entry in item.evidence:
            if _evidence_valid(entry, faction_map, request_data):
                evidence.append(entry.model_dump())
            else:
                ignored_evidence += 1
        if not evidence:
            dropped += 1
            continue
        named = list(dict.fromkeys(name.strip() for name in item.factions if name.strip() in faction_map))
        key = (item.category, item.severity, item.title.strip().casefold(), tuple(sorted(named)))
        if key in seen:
            continue
        seen.add(key)
        valid.append({
            "category": item.category, "severity": item.severity, "title": item.title.strip(),
            "detail": item.detail.strip(), "factions": named, "evidence": evidence,
            "suggestion": item.suggestion.strip(),
        })
    deterministic = precheck_factions(factions)
    deterministic_keys = {(item["category"], item["title"], tuple(sorted(item["factions"])))
                          for item in deterministic}
    combined = deterministic + [item for item in valid
                                if (item["category"], item["title"], tuple(sorted(item["factions"])))
                                not in deterministic_keys]
    order = {"basic_power": 0, "special_power": 1, "alignment_behavior": 2}
    combined.sort(key=lambda item: (0 if item["severity"] == "fix" else 1,
                                    order.get(item["category"], 9)))
    limitations = []
    if dropped:
        limitations.append(f"已忽略 {dropped} 条无法用资料原文核验的检查结论")
    if ignored_evidence and not dropped:
        limitations.append(f"有 {ignored_evidence} 条引文无法核验，已从对应结论中移除")
    verdict = "needs_revision" if any(item["severity"] == "fix" for item in combined) else "pass"
    return {
        "verdict": verdict,
        "summary": report.summary.strip(),
        "findings": combined[:60],
        "limitations": limitations,
        "factions_hash": factions_hash(factions),
    }
