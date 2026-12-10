"""分卷字数预算：把全书总字数按 343/352/3223 等权重串切到各卷。

路由与存储只依赖这里的纯函数，便于单测；比例串只允许 2—5 位、每位 1—9。
"""

from __future__ import annotations

import math
import re

RATIO_MIN_VOLUMES = 2
RATIO_MAX_VOLUMES = 5
MIN_VOLUME_WORDS = 1000
DEFAULT_CHAPTER_MIN = 2500
DEFAULT_CHAPTER_MAX = 3500
DEFAULT_CHAPTER_TARGET = 3000


class VolumeBudgetError(ValueError):
    """比例串或总字数无法切分为合法分卷预算。"""


def parse_ratio(value: str | None) -> list[int]:
    """把 ``343`` / ``3:4:3`` / ``3-4-3`` 解析为权重列表；空串返回空列表。

    只接受 2—5 位、每位 1—9 的权重，禁止 0 与分隔符以外的字符。
    """
    cleaned = re.sub(r"[\s:：,，、/\-]+", "", str(value or ""))
    if not cleaned:
        return []
    if not cleaned.isdigit():
        raise VolumeBudgetError("分卷比例只能包含数字和分隔符")
    if not RATIO_MIN_VOLUMES <= len(cleaned) <= RATIO_MAX_VOLUMES:
        raise VolumeBudgetError(f"分卷比例需要 {RATIO_MIN_VOLUMES}—{RATIO_MAX_VOLUMES} 位数字")
    weights = [int(character) for character in cleaned]
    if any(weight <= 0 for weight in weights):
        raise VolumeBudgetError("分卷比例每一位都必须大于 0")
    return weights


def normalize_ratio(value: str | None) -> str:
    """返回规范化的连续数字串；空值保持空串。"""
    return "".join(str(weight) for weight in parse_ratio(value))


def split_budget(total_words: int, weights: list[int]) -> list[int]:
    """按权重切分总字数，结果取整到 1000 字且总和严格等于总字数。

    舍入误差全部落到权重最大的卷（同权重时落到最后一卷），避免出现 299000/400000/301000
    这类零头；每卷至少保留 1000 字。
    """
    total = int(total_words or 0)
    if total <= 0:
        raise VolumeBudgetError("全书总字数必须大于 0")
    if not weights:
        raise VolumeBudgetError("分卷比例不能为空")
    if total < len(weights) * MIN_VOLUME_WORDS:
        raise VolumeBudgetError(
            f"总字数至少需要 {len(weights) * MIN_VOLUME_WORDS:,} 字才能切成 {len(weights)} 卷")
    unit = MIN_VOLUME_WORDS
    denominator = sum(weights)
    budgets = [
        max(unit, int(round(total * weight / denominator / unit)) * unit)
        for weight in weights
    ]
    difference = total - sum(budgets)
    if difference:
        target = max(range(len(weights)), key=lambda index: (weights[index], index))
        budgets[target] += difference
    if any(budget < unit for budget in budgets):
        raise VolumeBudgetError("总字数过小，无法保证每卷至少 1000 字")
    return budgets


def chapter_estimate(word_min: int, word_max: int) -> dict[str, int]:
    """按 2500—3500 字/章折算章节区间，口径与章节规划保持一致。"""
    low = max(1, math.ceil(int(word_min) / DEFAULT_CHAPTER_MAX)) if word_min else 1
    high = max(low, math.ceil(int(word_max) / DEFAULT_CHAPTER_MIN)) if word_max else low
    midpoint = ((int(word_min) or int(word_max)) + (int(word_max) or int(word_min))) / 2
    target = max(low, min(high, round(midpoint / DEFAULT_CHAPTER_TARGET)))
    return {"min": low, "max": high, "target": target}


def volume_budget(total_words: int, volume_number: int, ratio: str | None = "",
                  volume_count: int = 1, tolerance: float = 0.05) -> dict:
    """计算某一卷的字数预算与章节区间。

    - ``ratio`` 非空时，卷数由比例串位数决定，``volume_count`` 被忽略；
    - ``ratio`` 为空时按 ``volume_count`` 等分（默认 1 卷，即全书）；
    - 返回的 ``min``/``max`` 是预算的 ±``tolerance``，供章节规划保留弹性。
    """
    number = int(volume_number)
    if number < 1:
        raise VolumeBudgetError("卷号必须从 1 开始")
    weights = parse_ratio(ratio)
    if not weights:
        count = max(1, int(volume_count or 1))
        weights = [1] * count
    if number > len(weights):
        raise VolumeBudgetError(f"卷号 {number} 超出比例串的 {len(weights)} 卷")
    budgets = split_budget(total_words, weights)
    budget = budgets[number - 1]
    low = max(MIN_VOLUME_WORDS, int(round(budget * (1 - tolerance) / 1000)) * 1000)
    high = max(low + 1000, int(round(budget * (1 + tolerance) / 1000)) * 1000)
    chapters = chapter_estimate(low, high)
    return {
        "volume_number": number,
        "volume_count": len(weights),
        "weights": weights,
        "budget": budget,
        "min": low,
        "max": high,
        "chapter_min": chapters["min"],
        "chapter_max": chapters["max"],
        "chapter_target": chapters["target"],
    }
