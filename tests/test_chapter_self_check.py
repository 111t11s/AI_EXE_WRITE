"""章节正文落库后的自校验链路（misc_db 依赖可用）。"""

import asyncio

from api import novel_writing_api as writing
from api.writing_schemas import ChapterSelfCheck
from test_character_generation import novel  # noqa: F401 - pytest fixture


def test_chapter_self_check_can_read_misc_notes(novel, monkeypatch):
    async def fake_generate(role, context, payload=None):
        assert role is writing.agents.CHAPTER_SELF_CHECK
        return ChapterSelfCheck(summary="正文已自校验。", consistency_notes=[], misc_notes=[])

    monkeypatch.setattr(writing, "generate", fake_generate)
    receipt = {"warning": ""}
    context = {
        "project": {"id": novel["project"]},
        "world": {},
        "characters": [],
        "character_progress": [],
        "chapter": {"id": 1, "project_id": novel["project"], "chapter_number": 1,
                    "title": "第一章", "summary": "测试章节"},
    }
    result = asyncio.run(writing.with_chapter_self_check(
        receipt, 1, "测试正文", context, None, None, novel["engine"]))
    assert "自校验未完成" not in (result.get("warning") or "")
