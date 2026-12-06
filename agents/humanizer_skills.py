"""去 AI 味技能的加载器：把 humanizer 技能文本注入正文改写任务。"""

from pathlib import Path

from agents.llm_streaming import emit_generation_event
from agents.prose_skills import _skill_text
from core.app_logging import get_logger

logger = get_logger("humanizer_skills")
SKILL_ROOT = Path(__file__).resolve().parent / "skills" / "humanizer"


def humanizer_prompt() -> str:
    """返回整份去 AI 味技能（含元数据校验）。"""
    try:
        text = _skill_text(SKILL_ROOT, "humanizer", ("SKILL.md",), "去 AI 味")
    except Exception:  # 技能文件缺失时不要让整章改写失败
        logger.warning("去 AI 味技能加载失败，改用内置规则", exc_info=True)
        return ""
    emit_generation_event("status", message="已加载：中文正文去 AI 味技能")
    return text
