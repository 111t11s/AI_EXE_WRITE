"""一致性核对四阶段技能加载器。"""

from pathlib import Path

from agents.llm_streaming import emit_generation_event
from core.app_logging import get_logger


logger = get_logger("consistency_skills")
SKILL_ROOT = Path(__file__).resolve().parent / "skills"
STAGE_SKILLS = {
    "evidence": ("consistency-evidence", "一致性分片取证"),
    "compare": ("consistency-compare", "一致性跨片对照"),
    "merge": ("consistency-merge", "一致性结果合并"),
    "verify": ("consistency-verify", "一致性逐条验证"),
}


class ConsistencySkillError(RuntimeError):
    pass


def consistency_skill_prompt(stage: str) -> str:
    key, label = STAGE_SKILLS[stage]
    try:
        text = (SKILL_ROOT / key / "SKILL.md").read_text(encoding="utf-8")
        header, body = text.removeprefix("---\n").split("\n---\n", 1)
        if f"name: {key}" not in header or not body.strip():
            raise ValueError("技能内容不完整")
    except (OSError, ValueError) as exc:
        logger.error("一致性技能加载失败：阶段=%s，异常类型=%s", stage, type(exc).__name__)
        raise ConsistencySkillError(f"一致性技能「{label}」暂不可用") from exc
    emit_generation_event("status", message=f"已加载：{label}技能")
    return "\n\n本次使用的阶段技能：\n" + body.strip() + "\n"
