"""章节开篇与钩子形态：规划、契约、体检共用一份取值表。"""

OPENING_TYPES = {
    "dialogue": "对话引子",
    "conflict": "冲突引子",
    "countdown": "倒计时引子",
    "flashforward": "闪前碎片",
    "image": "意象引子",
    "mystery": "神秘独白",
    "scene": "场景引子",
}
HOOK_TYPES = {
    "reveal": "突然揭示",
    "crisis": "紧急危机",
    "unfinished": "未完成动作",
    "twist": "身份反转",
    "dilemma": "两难选择",
    "clue": "神秘线索",
    "deadline": "时间限制",
    "threat": "承诺或威胁",
    "vanish": "离奇消失",
    "subtext": "言外之意",
    "image": "意象钩子",
    "echo": "回声钩子",
    "blank": "留白钩子",
}


def label(mapping: dict, key: str) -> str:
    return mapping.get((key or "").strip(), "")


def opening_label(key: str) -> str:
    return label(OPENING_TYPES, key)


def hook_label(key: str) -> str:
    return label(HOOK_TYPES, key)


def shape_prompt() -> str:
    """给规划角色的可选值说明。"""
    return ("每章还要给出三个形态字段：\n"
            f"- opening_type 取以下之一：{'、'.join(f'{key}（{name}）' for key, name in OPENING_TYPES.items())}；\n"
            f"- hook_type 取以下之一：{'、'.join(f'{key}（{name}）' for key, name in HOOK_TYPES.items())}；\n"
            "- hook_strength 取 1—5：卷内开头 2—3，推进段 3，高潮或卷末 4—5；同一卷不要每章都用同一个钩子类型。\n"
            "开篇与钩子要与本章 summary 里写的场景一致，不要为了凑类型另造情节。")
