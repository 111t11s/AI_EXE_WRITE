"""新建小说生成结果的原创性校验：不得复用所选模板及来源作品的名称或原文设定。"""

import re

SKIP_FIELDS = {"template_source"}


def _normalize(value) -> str:
    return re.sub(r"[\s\W_]+", "", str(value or "")).casefold()


def template_avoid_names(request) -> list[str]:
    """收集所选模板名称与来源作品名，供提示词和结果校验使用。"""
    names, seen = [], set()
    for group in (getattr(request, "selected_templates", None),
                  getattr(request, "faction_templates", None),
                  getattr(request, "plot_templates", None),
                  getattr(request, "auxiliary_world_templates", None)):
        for item in group or []:
            if not isinstance(item, dict):
                continue
            for key in ("name", "source"):
                raw = str(item.get(key) or "").strip()
                norm = _normalize(raw)
                if not raw or len(norm) < 2 or norm in seen:
                    continue
                seen.add(norm)
                names.append(raw[:80])
    return names[:80]


def _source_groups(items) -> list[dict]:
    groups = {}
    for kind, item in items:
        if not isinstance(item, dict):
            continue
        source = str(item.get("source") or "").strip()
        norm = _normalize(source)
        if not source or not norm:
            continue
        group = groups.setdefault(norm, {"source": source, "count": 0, "names": [], "kinds": []})
        group["count"] += 1
        name = str(item.get("name") or "").strip()
        if name and name not in group["names"]:
            group["names"].append(name)
        if kind and kind not in group["kinds"]:
            group["kinds"].append(kind)
    return sorted(groups.values(), key=lambda item: (-item["count"], item["source"]))[:12]


def template_source_groups(request) -> list[dict]:
    """返回所选模板中来自同一来源作品的数量，供提示词和前端提示同源风险。"""
    references = getattr(request, "reference_templates", None) or []
    if references:
        items = [(str(item.get("template_kind") or "模板"), item)
                 for item in references if isinstance(item, dict)]
    else:
        items = []
        for kind, field in (("world", "selected_templates"), ("faction", "faction_templates"),
                            ("plot", "plot_templates"), ("world_aux", "auxiliary_world_templates")):
            for item in getattr(request, field, None) or []:
                items.append((kind, item))
    return [group for group in _source_groups(items) if group["count"] >= 2]


def _texts(value, skip_keys=()) -> list[str]:
    if isinstance(value, dict):
        return [text for key, item in value.items() if key not in skip_keys
                for text in _texts(item, skip_keys)]
    if isinstance(value, (list, tuple)):
        return [text for item in value for text in _texts(item, skip_keys)]
    text = str(value or "")
    return [text] if text else []


def check_original_result(result, avoid_names) -> None:
    data = result.model_dump(mode="json") if hasattr(result, "model_dump") else result
    texts = [text for text in _texts(data, skip_keys=SKIP_FIELDS) if text]
    hits = []
    for raw in avoid_names or []:
        norm = _normalize(raw)
        if not norm:
            continue
        for text in texts:
            if raw in text or (len(norm) >= 3 and norm in _normalize(text)):
                hits.append(raw)
                break
    if hits:
        raise ValueError("生成结果沿用了所选模板的名称或来源名称："
                         + "、".join(sorted(set(hits))[:3]) + "，必须改名并改写设定")
