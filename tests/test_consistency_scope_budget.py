"""一致性核对的上下文预算：设定资料多时也要装得下，装不下先删体检提示、再放宽。"""

import json

from api.consistency_scope import MAX_STAGE_CONTEXT, build_consistency_scope, fit_scope_budget


def size(scope):
    return len(json.dumps(scope, ensure_ascii=False, default=str))


def chapters(count=6, chars=3600):
    return [{"id": index, "project_id": 1, "volume_id": 1, "chapter_number": index,
             "title": f"第 {index} 章", "summary": "章节摘要" * 20,
             "content": "他推开门，风雪灌进来。" * (chars // 12), "status": "draft"}
            for index in range(1, count + 1)]


def people(count=24):
    return [{"id": index, "name": f"角色{index}", "role": "配角", "summary": "背景" * 200,
             "personality": "谨慎" * 100, "goal": "活下去" * 60, "motivation": "报恩" * 60,
             "weakness": "多疑" * 60, "character_arc": "从孤身到结盟" * 60,
             "abilities": "打探消息" * 60, "status": "active", "faction_id": None}
            for index in range(1, count + 1)]


def context(count_chapters=6):
    rows = chapters(count_chapters)
    return {
        "project": {"id": 1, "title": "测试"}, "outline": {"id": 1, "version_no": 1,
                                                           "summary": "主线" * 50, "central_conflict": "冲突"},
        "world": {"id": 1, "summary": "世界" * 120, "rules": "规则" * 200, "era": "古代"},
        "volumes": [{"id": 1, "volume_number": 1, "title": "第一卷", "summary": "卷摘要" * 40,
                     "protagonist_goal": "目标" * 20, "main_conflict": "冲突" * 20,
                     "climax": "高潮" * 20, "ending_hook": "钩子" * 20,
                     "beats": [{"id": index, "sort_order": index, "title": f"节点{index}",
                                "summary": "节点摘要" * 20} for index in range(1, 6)],
                     "cast": []}],
        "characters": people(),
        "character_relationships": [{"source_character_id": 1, "target_character_id": 2,
                                     "relationship_type": "同行", "description": "一起查案" * 20}],
        "faction": [], "region": [], "power_system": [], "power_ranks": [], "cheat_system": [],
        "foreshadows": [{"id": index, "title": f"伏笔{index}", "summary": "伏笔摘要" * 20,
                         "category": "物品", "planted_chapter_id": 1, "paid_chapter_id": None}
                        for index in range(1, 9)],
        "selected_chapters": rows, "payoff_chapters": [], "payoff_pairs": [],
        "scope_notes": [], "known_health_issues": [
            {"chapter": index, "kind": "quote", "detail": "引号不配对，检查第 %d 章对话排版。" % index}
            for index in range(1, 16)],
    }


def test_scope_fits_stage_budget_with_many_characters():
    scope = build_consistency_scope(context(), chapters(), include_content=True)
    assert size(scope) <= MAX_STAGE_CONTEXT
    assert len(scope["known_health_issues"]) <= 8
    assert scope["selected_chapters"][0]["content"].startswith("他推开门")


def test_health_issues_are_dropped_before_content():
    payload = context()
    # 把预算压到刚好只够正文：应先丢体检提示，而不是正文。
    scope = build_consistency_scope(payload, chapters(), include_content=True)
    tight = size(scope) - 400
    trimmed = fit_scope_budget(scope, max_chars=tight)
    assert size(trimmed) <= tight
    assert trimmed["known_health_issues"] == []
    assert "体检已知项因上下文预算被省略" in " ".join(trimmed["scope_notes"])
    assert trimmed["selected_chapters"][0]["content"].startswith("他推开门")


def test_scope_raises_only_when_content_alone_overflows():
    payload = context()
    payload["known_health_issues"] = []
    scope = build_consistency_scope(payload, chapters(), include_content=True)
    content_only = size({"selected_chapters": scope["selected_chapters"]})
    assert content_only < size(scope)
    # 预算比正文还小：无论如何都装不下，必须报错而不是静默丢正文。
    try:
        fit_scope_budget(scope, max_chars=content_only - 10)
    except Exception as exc:  # ConsistencyContextError
        assert "超过安全预算" in str(exc)
    else:
        raise AssertionError("正文装不下时应抛 ConsistencyContextError")
