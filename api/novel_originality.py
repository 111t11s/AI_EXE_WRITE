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
                  getattr(request, "plot_templates", None)):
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
