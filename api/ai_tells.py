"""中文正文的 AI 痕迹确定性检查（不调用模型）。

规则来自 `meterials/humanizer-main` 的结构化思路，针对中文网文换成具体词表与句式：
对比句、总结腔、空泛拔高、套路神态、惯性副词、泛化比喻、破折号/省略号滥用、单句成段。
只做统计和提示，不改正文；改写交给「去 AI 味」任务。
"""

import re

CJK = re.compile(r"[\u4e00-\u9fff]")

# (key, 标签, 正则)。顺序按"出现在 AI 文本里的可信度"排。
RULES = (
    ("contrast", "「不是…而是…」式对比", r"不是[^。！？\n、]{1,24}?(?:而是|，是)"),
    ("not_only", "「不仅…而且…」堆叠", r"不仅[^。！？\n]{1,24}?(?:而且|更是|还)"),
    ("summary", "总结腔", r"(?:总而言之|总之|综上|不得不说|值得一提的是|更重要的是|更难得的是|归根结底|说到底)"),
    ("vague", "空泛拔高", r"(?:难以言喻|无法言喻|不可名状|不容置疑|意味深长|前所未有|淋漓尽致|跃然纸上|令人窒息|震撼人心|莫名(?:的|其妙))"),
    ("gesture", "套路神态", r"(?:眼中闪过(?:一丝|一抹|一道)|嘴角(?:勾起|扬起|浮现)(?:一抹|一丝)?|眉头(?:微皱|紧锁|一皱)|心中一凛|心中一沉|心头一紧|瞳孔(?:骤缩|微缩|一缩))"),
    ("adverb", "惯性副词", r"(?:缓缓|不禁|顿时|瞬间|不由得|下意识(?:地)?|微微)"),
    ("simile", "泛化比喻", r"(?:仿佛|宛如|犹如|宛若|好似)"),
    ("dash", "破折号", r"——"),
    ("ellipsis", "省略号", r"……"),
)

SHORT_PARAGRAPH_CJK = 12
SHORT_PARAGRAPH_MIN = 3


def cjk_count(text: str) -> int:
    return len(CJK.findall(text or ""))


def _samples(text: str, pattern: str, limit: int = 3) -> list[str]:
    samples = []
    for match in re.finditer(pattern, text):
        start = max(0, match.start() - 12)
        end = min(len(text), match.end() + 12)
        snippet = re.sub(r"\s+", " ", text[start:end]).strip()
        if snippet and snippet not in samples:
            samples.append(snippet)
        if len(samples) >= limit:
            break
    return samples


def short_paragraphs(text: str) -> list[str]:
    """短叙述段：AI 常用的"单句成段"。对话行天然短，不算。"""
    paragraphs = [re.sub(r"\s+", " ", item).strip() for item in re.split(r"\n+", text or "") if item.strip()]
    return [item for item in paragraphs
            if cjk_count(item) <= SHORT_PARAGRAPH_CJK
            and re.search(r"[。！？…]$", item)
            and not re.search(r"[「」『』“”\"]", item)]


def short_paragraph_runs(text: str) -> list[list[str]]:
    """连续 3 段以上的短叙述段才算"单句成段"痕迹；偶尔一句短段是正常写法。"""
    paragraphs = [re.sub(r"\s+", " ", item).strip() for item in re.split(r"\n+", text or "") if item.strip()]
    short_flags = [cjk_count(item) <= SHORT_PARAGRAPH_CJK
                   and bool(re.search(r"[。！？…]$", item))
                   and not re.search(r"[「」『』“”\"]", item)
                   for item in paragraphs]
    runs, current = [], []
    for item, is_short in zip(paragraphs, short_flags):
        if is_short:
            current.append(item)
            continue
        if len(current) >= SHORT_PARAGRAPH_MIN:
            runs.append(current)
        current = []
    if len(current) >= SHORT_PARAGRAPH_MIN:
        runs.append(current)
    return runs


def scan(text: str) -> dict:
    """返回 {total, per_1000, findings:[{key,label,count,samples}]}，按出现次数降序。"""
    body = text or ""
    cjk = cjk_count(body) or 1
    findings = []
    total = 0
    for key, label, pattern in RULES:
        count = len(re.findall(pattern, body))
        if not count:
            continue
        findings.append({"key": key, "label": label, "count": count,
                         "samples": _samples(body, pattern)})
        total += count
    runs = short_paragraph_runs(body)
    if runs:
        shorts = [item for run in runs for item in run]
        findings.append({"key": "short_para", "label": "单句成段收尾", "count": len(shorts),
                         "samples": shorts[:3]})
        total += len(shorts)
    findings.sort(key=lambda row: (-row["count"], row["key"]))
    return {"total": total, "per_1000": round(total * 1000 / cjk, 1), "findings": findings}


def level_for(report: dict) -> str | None:
    """密度达到建议改写的阈值时返回提示级别。"""
    per_1000 = report.get("per_1000") or 0
    if per_1000 >= 12:
        return "fix"
    if per_1000 >= 6:
        return "advise"
    return None


def summary_line(report: dict, limit: int = 3) -> str:
    findings = report.get("findings") or []
    if not findings:
        return "未发现明显的 AI 痕迹。"
    top = "、".join(f"{row['label']}×{row['count']}" for row in findings[:limit])
    return f"每千字 {report.get('per_1000')} 处，主要是：{top}。"
