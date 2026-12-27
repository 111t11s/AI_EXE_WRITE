"""角色生成结果统一收敛为一位主角。"""

from typing import Any


def normalize_single_protagonist(characters: list[Any], *, prefer_lead_candidate: bool = False):
    """从模型生成的角色中确定唯一主角，并把其余角色降为配角/对手。

    模型即使仍返回多个「主角候选」，这里也会固定取第一位为主角，其余角色
    移除候选标签；返回被选中的主角对象。
    """
    items = list(characters or [])
    if not items:
        return None
    protagonist = next((item for item in items if getattr(item, "is_protagonist", False)), None)
    if protagonist is None:
        protagonist = next((item for item in items if str(getattr(item, "role", "") or "").strip().startswith("主角")), None)
    if protagonist is None and prefer_lead_candidate:
        protagonist = next((item for item in items if getattr(item, "can_be_protagonist", False)), None)
    if protagonist is None:
        protagonist = items[0]

    for item in items:
        if hasattr(item, "is_protagonist"):
            item.is_protagonist = item is protagonist
        if hasattr(item, "can_be_protagonist"):
            item.can_be_protagonist = item is protagonist
        role = str(getattr(item, "role", "") or "").strip()
        if item is protagonist:
            role = role.replace("主角候选", "主角")
            if not role.startswith("主角"):
                role = f"主角·{role or '核心人物'}"
        else:
            role = role.replace("主角候选·", "").replace("主角候选", "")
            if role.startswith("主角·"):
                role = role[3:]
            if not role:
                role = "核心角色"
        item.role = role[:120]
    return protagonist
