"""角色模板分类规则：叙事位置、功能标签与主角候选资格。"""

ROLE_POSITIONS = ("主角", "核心角色", "配角", "背景群像")
ROLE_FUNCTIONS = (
    "男主", "女主", "红颜·道侣", "反派·对手", "导师·引路人", "亲人·羁绊",
    "盟友·战友", "组织·阵营核心", "特殊存在", "其他",
)
LEGACY_CATEGORY_TO_POSITION = {
    "主角": "主角",
    "女主": "核心角色",
    "反派": "核心角色",
    "配角": "配角",
    "其他": "背景群像",
}
LEGACY_CATEGORY_FUNCTIONS = {
    "女主": ("女主",),
    "反派": ("反派·对手",),
    "其他": ("其他",),
}


def template_lead_candidate(template) -> bool:
    """模板是否可作新书主角候选；仅在没有新字段时兼容旧分类字段。"""
    if not isinstance(template, dict):
        return False
    value = template.get("lead_candidate")
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str) and value.strip().lower() in {"true", "1", "yes", "是"}:
        return True
    position = str(template.get("role_position") or "").strip()
    if position:
        return position == "主角"
    return str(template.get("category") or "").strip() == "主角"
