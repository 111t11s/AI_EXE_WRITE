"""全书确定性体检：章号、引号、字数、节奏、对话占比、人物断档、章末钩子、重复短语。"""

from api.novel_health import (build_health_report, dialogue_ratio, numbering_issues, presence_gaps,
                              repeated_phrases, rhythm_flags)

BODY = ("他把信折好，塞进内袋。\n\n"
        "「你确定要走？」她问。\n\n"
        "「确定。」他没有回头。\n\n"
        "门在身后合上。") * 30


def chapter(number, content=BODY, title=None, words=None, summary="摘要"):
    return {"chapter_number": number, "title": title or f"第 {number} 章", "content": content,
            "word_count": words if words is not None else len(content), "actual_summary": summary,
            "status": "draft"}


def kinds(report):
    return {row["kind"] for row in report["findings"]}


def test_numbering_detects_gaps_and_duplicates():
    assert numbering_issues([1, 2, 4]) == ["章号断档：缺第 3 章"]
    assert numbering_issues([1, 1, 3]) == ["章号重复：第 1 章", "章号断档：缺第 2 章"]
    assert numbering_issues([]) == []


def test_clean_book_passes():
    report = build_health_report([chapter(1), chapter(2)], [])
    # 完全重复的正文会触发「短语重复」，这里只要求没有必须处理/建议级的结论
    assert [row for row in report["findings"] if row["level"] != "note"] == []
    assert {row["name"] for row in report["checks"] if row["level"] == "pass"}
    assert report["stats"]["chapters"] == 2 and report["stats"]["written"] == 2


def test_quote_and_missing_summary_are_reported():
    report = build_health_report([chapter(1, content="「短。", summary="")], [])
    assert {"quote", "words", "summary"} <= kinds(report)
    levels = {row["kind"]: row["level"] for row in report["findings"]}
    assert levels["quote"] == "fix" and levels["summary"] == "note"


def test_fact_conflicts_json_text_is_reported():
    row = chapter(1)
    row["fact_conflicts"] = '[{"name":"末班时间","fact_value":"18:20","conflict":"正文写成20:15"}]'
    report = build_health_report([row], [])
    findings = [item for item in report["findings"] if item["kind"] == "fact"]
    assert findings and "18:20" in findings[0]["detail"] and "20:15" in findings[0]["detail"]


def test_rhythm_drift_uses_median():
    rows = [chapter(1, words=3000), chapter(2, words=3000), chapter(3, words=1000),
            chapter(4, words=3000), chapter(5, words=3000)]
    findings = rhythm_flags(rows)
    assert [row["chapter"] for row in findings] == [3]
    assert findings[0]["level"] == "advise"
    assert rhythm_flags([chapter(1, words=500)], minimum=800)[0]["level"] == "fix"


def test_dialogue_ratio_and_repeats():
    assert dialogue_ratio("「走吧。」他说。") > 0
    assert dialogue_ratio("他没有说话。") == 0
    text = "旧船票的日期" * 10
    phrases = repeated_phrases([text])
    assert phrases and phrases[0]["phrase"] in text
    report = build_health_report([dict(chapter(index, content=text)) for index in (1, 2, 3)], [])
    assert "repeats" in kinds(report)


def test_presence_gap_needs_history():
    chapters = [chapter(index, content="陈默出现。" if index in (1, 2, 3, 9) else BODY)
                for index in range(1, 10)]
    findings = presence_gaps(chapters, [{"name": "陈默", "role": "配角"}])
    assert findings and findings[0]["kind"] == "presence"
    assert "第 3" in findings[0]["detail"] or "第 4" in findings[0]["detail"]
    # 只出现过一次的角色不报断档
    assert presence_gaps([chapter(1, content="陈默路过。"), chapter(2)], [{"name": "陈默"}]) == []


def test_ending_shape_is_note():
    long_tail = BODY + "\n\n" + "他站在门口想着那些没说完的话，" * 14
    report = build_health_report([chapter(1, content=long_tail)], [])
    assert "ending" in kinds(report)
    assert [row["level"] for row in report["findings"] if row["kind"] == "ending"] == ["note"]


def test_report_serializes_stats_and_checks():
    report = build_health_report([chapter(1), chapter(2, summary="")], [{"name": "沈砚"}])
    assert report["checks"] and {"key", "name", "level", "count"} <= set(report["checks"][0])
    assert isinstance(report["stats"]["words"], int)
    assert "presence" in report


def test_findings_carry_chapter_id_for_jump():
    chapters = [{"id": 7, "chapter_number": 1, "title": "第 1 章", "content": "正文" * 300,
                 "word_count": 600, "actual_summary": "", "status": "draft"},
                {"id": 8, "chapter_number": 2, "title": "第 2 章", "content": "正文" * 300,
                 "word_count": 600, "actual_summary": "", "status": "draft"}]
    report = build_health_report(chapters, [])
    with_chapter = [row for row in report["findings"] if row.get("chapter")]
    assert with_chapter and all(row.get("chapter_id") in {7, 8} for row in with_chapter)
    assert {row["chapter_id"] for row in with_chapter} == {7, 8}


def test_saved_word_range_and_post_checks_are_reported():
    row = chapter(1)
    row["word_range"] = {"min": 1, "max": 2}
    row["check_state"] = {
        "self_check": {"notes": ["主角年龄与前文不一致"]},
        "review": {"report": {"verdict": "revise", "summary": "需要修改", "issues": [
            {"severity": "major", "evidence": "他把信折好。", "suggestion": "补足动机"}]}},
        "conformance": {"report": {"verdict": "partial", "summary": "部分符合", "issues": [
            {"severity": "minor", "category": "state", "title": "状态不符",
             "evidence": "他把信折好。", "suggestion": "补充伤势"}]}},
    }
    report = build_health_report([row], [])
    kinds = {item["kind"] for item in report["findings"]}
    assert {"words", "self_check", "review", "conformance"} <= kinds
    levels = {item["kind"]: item["level"] for item in report["findings"]}
    assert levels["review"] == "fix" and levels["conformance"] == "advise"
    assert {"self_check", "review", "conformance"} <= {item["key"] for item in report["checks"]}
