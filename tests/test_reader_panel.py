"""读者评审团：阅读范围隔离、汇总与固定平均分。"""

import asyncio
from types import SimpleNamespace

from api import reader_panel_api as panel
from api import novel_writing_api as writing
from api.reader_schemas import (ReaderDropOff, ReaderIssue, ReaderPanelRequest, ReaderPanelSummary,
                                ReaderReview, ReaderScores)
from api.writing_schemas import ChapterContentDraft, DraftReceipt, DraftRequest


MATERIAL = {
    "project": {"title": "测试书", "genre": "都市异能", "tone": "悬疑", "premise": "查旧案"},
    "world": {"summary": "世界摘要", "rules": "雾中不能回头"},
    "characters": [{"name": "沈青", "age": "24", "appearance": "无鞘短刀"}],
    "outline": {"summary": "旧案大纲"},
    "volume": {"title": "第一卷"},
    "plot_beats": [{"title": "节点一"}],
    "facts": [{"name": "旧灯", "value": "未登记"}],
    "chapters": [{"chapter_number": 1, "title": "雾夜", "content": "正文"}],
    "continuity_chapters": [{"chapter_number": 1, "title": "雾夜", "content": "正文",
                             "plan_contract": {"must_not_repeat": ["旧灯"]}}],
}


def test_reader_scopes_do_not_leak_internal_material():
    passerby = panel.role_context(MATERIAL, "passerby")
    assert "outline" not in passerby and "world" not in passerby and "facts" not in passerby
    assert "characters" not in passerby
    lore = panel.role_context(MATERIAL, "lore")
    assert lore["world"]["summary"] == "世界摘要"
    continuity = panel.role_context(MATERIAL, "continuity")
    assert continuity["facts"][0]["name"] == "旧灯"
    assert continuity["chapters"][0]["plan_contract"]["must_not_repeat"] == ["旧灯"]
    editor = panel.role_context(MATERIAL, "editor")
    assert editor["outline"]["summary"] == "旧案大纲"


def test_reader_average_scores():
    rows = [
        {"review": {"scores": {"comprehension": 6, "opening": 7, "retention": 5,
                               "payoff": 4, "freshness": 5}}},
        {"review": {"scores": {"comprehension": 8, "opening": 7, "retention": 9,
                               "payoff": 6, "freshness": 5}}},
    ]
    average = panel.average_scores(rows)
    assert average.comprehension == 7 and average.retention == 7


def test_reader_panel_aggregates_six_roles(monkeypatch):
    review = ReaderReview(
        can_follow=True,
        verdict="能看懂，但开头铺垫偏长。",
        scores=ReaderScores(comprehension=7, opening=6, retention=6, payoff=5, freshness=4),
        drop_off_points=[ReaderDropOff(chapter_number=1, evidence="风灯", reason="日常过多")],
        issues=[ReaderIssue(severity="P1", area="pacing", chapter_number=1, quote="风灯",
                            reader_impact="读者可能弃读", suggestion="压缩日常")],
        top_suggestions=["压缩日常"],
    )
    calls = []

    async def fake_load(_project_id, _chapter_ids, _engine):
        return MATERIAL

    async def fake_child(**kwargs):
        calls.append(kwargs["kind"])
        return review.model_dump(mode="json")

    async def fake_generate(role, context, payload):
        assert "reviews" in context
        return ReaderPanelSummary(overall_verdict="整体能读懂，节奏需压缩。",
                                  top_issues=[], top_strengths=["钩子明确"],
                                  priority_actions=["压缩日常"], reader_disagreements=[])

    monkeypatch.setattr(panel, "_load_material", fake_load)
    monkeypatch.setattr(panel, "run_child", fake_child)
    monkeypatch.setattr(panel, "generate", fake_generate)
    result = asyncio.run(panel._run_reader_panel(
        7, [1], ReaderPanelRequest(chapter_limit=1), SimpleNamespace(id=1), None))
    assert result["project_title"] == "测试书"
    assert len(result["readers"]) == 6
    assert calls == ["reader_review"] * 6
    assert result["average_scores"]["comprehension"] == 7
    assert result["summary"]["priority_actions"] == ["压缩日常"]


def _gate_report(values):
    return {"readers": [
        {"reader_id": f"r{index}", "reader_name": f"读者{index}",
         "review": {"scores": {"comprehension": value, "opening": 8, "retention": 8,
                               "payoff": 8, "freshness": 8}}}
        for index, value in enumerate(values)
    ], "failed_readers": []}


def test_reader_gate_requires_three_readers_at_eight():
    passed = panel.reader_gate_result(_gate_report([8.5, 8.4, 7.0, 9.0, 6.0, 7.0]))
    assert passed["passed"] is True and passed["passed_count"] == 3
    failed = panel.reader_gate_result(_gate_report([8.5, 8.4, 7.0, 6.0, 7.0, 7.0]))
    assert failed["passed"] is False and failed["passed_count"] == 2


def test_reader_gate_feedback_contains_concrete_issues():
    report = {
        "readers": [], "failed_readers": [],
        "summary": {"overall_verdict": "节奏拖沓。", "top_issues": [{
            "severity": "P0", "area": "pacing", "chapter_number": 2,
            "problem": "重复发现残片。", "suggestion": "改为清晨新事件。"}],
            "priority_actions": ["删掉重复发现。"]},
    }
    gate = panel.reader_gate_result(_gate_report([7.0, 7.0, 7.0, 7.0, 7.0, 7.0]))
    feedback = panel.reader_gate_feedback(report, gate)
    assert "未通过" in feedback and "重复发现残片" in feedback and "删掉重复发现" in feedback


def test_reader_gate_retries_with_feedback(monkeypatch):
    failed = panel.reader_gate_result(_gate_report([7.0, 7.0, 7.0, 7.0, 7.0, 7.0]))
    passed = panel.reader_gate_result(_gate_report([8.5, 8.5, 8.5, 8.5, 8.5, 8.5]))
    calls = {"review": 0, "rewrite": 0}

    async def fake_review(*_args, **_kwargs):
        calls["review"] += 1
        if calls["review"] == 1:
            return failed, {"summary": {"overall_verdict": "有问题", "top_issues": [],
                                        "priority_actions": ["压缩节奏"]}, "failed_readers": []}
        return passed, {"summary": {"overall_verdict": "通过", "top_issues": [],
                                    "priority_actions": []}, "failed_readers": []}

    async def fake_load(*_args, **_kwargs):
        return {"chapter": {"id": 1, "content": "旧正文"}}

    async def fake_attach(*args):
        return args[-1]

    async def fake_generate(_role, _context, payload):
        calls["rewrite"] += 1
        assert "压缩节奏" in payload.instruction
        return ChapterContentDraft(content="新正文" * 40)

    async def fake_fit(_context, content, *_args):
        return content, []

    def fake_save(*_args):
        return DraftReceipt(chapter_id=1, word_count=3, warning="")

    def fake_merge(*_args, **kwargs):
        return kwargs.get("reader_gate")

    monkeypatch.setattr(panel, "review_chapter_gate", fake_review)
    monkeypatch.setattr(writing, "load_context", fake_load)
    monkeypatch.setattr(writing, "attach_chapter_characters", fake_attach)
    monkeypatch.setattr(writing, "attach_project_facts", fake_attach)
    monkeypatch.setattr(writing, "generate", fake_generate)
    monkeypatch.setattr(writing, "fit_chapter_length", fake_fit)
    monkeypatch.setattr(writing, "save_rewritten_draft", fake_save)
    monkeypatch.setattr(writing, "merge_chapter_check_state", fake_merge)
    content, context, receipt, gate = asyncio.run(writing.enforce_reader_gate(
        1, 7, DraftRequest(model="test", target_characters=2000), SimpleNamespace(id=1), None,
        DraftReceipt(chapter_id=1, word_count=2), None, {"chapter": {"content": "旧正文"}}))
    assert content == "新正文" * 40 and context["chapter"]["content"] == "新正文" * 40
    assert receipt.chapter_id == 1 and gate["passed"] is True and calls == {"review": 2, "rewrite": 1}
