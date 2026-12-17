"""章节机械检查：只做确定性判断，不调用模型。

移植自 chinese-novelist-skill 的审读引擎（`scripts/visual/analysis.mjs`），裁剪成
本项目能直接用的三项：章末钩子形态、引号配对、字数区间。结论可稳定复现，
放进审读结果里作为"机器意见"，与模型给的建议分开显示。
"""

from api.ai_tells import level_for, scan, summary_line
import re

CJK = re.compile(r"[\u4e00-\u9fff]")
PARAGRAPH_SPLIT = re.compile(r"\n{2,}")
# 章末钩子理想形态：独立成段、最好一句、不拖沓
HOOK_MAX_SENTENCES = 2
HOOK_MAX_CHARS = 140


def cjk_count(text: str) -> int:
    return len(CJK.findall(text or ""))


def visible_length(text: str) -> int:
    """全站统一的『字数』口径：去掉空白后的字符数（含标点）。"""
    return sum(not char.isspace() for char in (text or ""))


def quote_balance(text: str) -> dict:
    """中文引号是否配对；不配对通常是对话排版写坏了。"""
    text = text or ""
    broken = [opening for opening, closing in (("「", "」"), ("『", "』"))
              if text.count(opening) != text.count(closing)]
    return {"balanced": not broken, "broken": broken}


def ending_shape(text: str) -> dict:
    """看正文最后一段的句数与字数，用来判断钩子是否独立成段。"""
    paragraphs = [paragraph.strip() for paragraph in PARAGRAPH_SPLIT.split(text or "") if paragraph.strip()]
    last = paragraphs[-1] if paragraphs else ""
    plain = re.sub(r"^[>#\s\-*]+", "", last)
    plain = re.sub(r"[*_`「」『』“”]", "", plain)
    sentences = [sentence for sentence in re.split(r"[。！？…]+", plain) if sentence.strip()]
    return {"text": plain[:120], "chars": cjk_count(plain), "sentences": len(sentences)}


def chapter_checks(content: str, *, word_count: int | None = None,
                   word_range: dict | None = None, min_chars: int = 600) -> list[dict]:
    """返回 [{code, level, message}]；level 为 fix（必须处理）或 advise（建议核对）。"""
    text = (content or "").strip()
    if not text:
        return []
    findings = []
    count = visible_length(text) if word_count is None else int(word_count)
    if count < min_chars:
        findings.append({"code": "too_short", "level": "fix",
                         "message": f"正文仅 {count} 字，低于单章最低 {min_chars} 字，基本无法成立。"})
    balance = quote_balance(text)
    if not balance["balanced"]:
        findings.append({"code": "quote", "level": "fix",
                         "message": f"引号不配对（{('、'.join(balance['broken']))} 数量不等），对话排版需要修。"})
    shape = ending_shape(text)
    if shape["sentences"] > HOOK_MAX_SENTENCES or shape["chars"] > HOOK_MAX_CHARS:
        findings.append({"code": "ending", "level": "advise",
                         "message": (f"章末段 {shape['sentences']} 句 / {shape['chars']} 字，"
                                     f"建议钩子独立成段、尽量一句；若不是刻意收束，检查结尾是否拖沓。")})
    if word_range:
        low, high = int(word_range.get("min") or 0), int(word_range.get("max") or 0)
        if low and high and not low <= count <= high:
            findings.append({"code": "word_range", "level": "advise",
                             "message": f"本章 {count} 字，不在分卷预算折算的 {low}—{high} 字区间内。"})
    tells = scan(text)
    tells_level = level_for(tells)
    if tells_level:
        findings.append({"code": "ai_tells", "level": tells_level,
                         "message": f"AI 痕迹偏多：{summary_line(tells)}可用「减弱 AI 痕迹」改写。"})
    return findings
