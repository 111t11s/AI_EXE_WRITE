"""章节符合度技能加载。"""

from pathlib import Path

from agents.llm_streaming import emit_generation_event


SKILL_PATH = Path(__file__).resolve().parent / "skills" / "chapter-conformance" / "SKILL.md"


def chapter_conformance_skill_prompt() -> str:
    text = SKILL_PATH.read_text(encoding="utf-8").removeprefix("---\n")
    _, body = text.split("\n---\n", 1)
    emit_generation_event("status", message="已加载：章节符合度核对技能")
    return "\n\n本次使用的章节符合度技能：\n" + body.strip() + "\n"
