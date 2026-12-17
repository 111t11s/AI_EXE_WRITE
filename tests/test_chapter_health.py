"""章节机械检查：引号配对、章末钩子形态、字数区间。"""

from api.chapter_health import chapter_checks, cjk_count, ending_shape, quote_balance, visible_length

BODY = (
    "他把信折好，塞进内袋。\n\n"
    "「你确定要走？」她问。\n\n"
    "「确定。」他没有回头，声音很轻。\n\n"
    "门在身后合上，走廊尽头的灯闪了一下。"
)


def test_cjk_count_ignores_punctuation():
    assert cjk_count("他说：「走。」") == 3
    assert cjk_count("abc 123 ，。！") == 0


def test_visible_length_counts_non_whitespace_characters():
    assert visible_length("他说：「走。」\n下一段") == 10
    assert visible_length("  a \n\t b  ") == 2


def test_quote_balance_detects_missing_closer():
    assert quote_balance("「走。」")["balanced"] is True
    assert quote_balance("「走。") == {"balanced": False, "broken": ["「"]}
    assert quote_balance("『甲』『乙")["broken"] == ["『"]


def test_ending_shape_reads_last_paragraph_only():
    shape = ending_shape(BODY + "\n\n他只说了一句：「明天见。」\n\n灯灭了。")
    assert shape["sentences"] == 1
    assert shape["chars"] == 3
    long_shape = ending_shape("开头一段。\n\n他站了很久，想起很多事，最后还是走了。天已经黑了，街上没有人，只有风。")
    assert long_shape["sentences"] >= 2


def test_clean_chapter_has_no_findings():
    assert chapter_checks(BODY, word_count=2000, word_range={"min": 1500, "max": 2500}) == []


def test_short_and_unbalanced_reports_are_fix_level():
    codes = {item["code"] for item in chapter_checks("「短。", word_count=20)}
    assert codes == {"too_short", "quote"}


def test_long_ending_is_advise_level():
    content = BODY + "\n\n" + "他站在门口，想着那些没有说出口的话，又想起许多年前的雨夜，" * 6
    findings = chapter_checks(content, word_count=2000)
    assert [item["level"] for item in findings if item["code"] == "ending"] == ["advise"]


def test_word_range_mismatch_is_advise_level():
    findings = chapter_checks(BODY, word_count=900, word_range={"min": 1500, "max": 2500})
    assert [item["code"] for item in findings] == ["word_range"]
    assert findings[0]["level"] == "advise"


def test_empty_content_returns_nothing():
    assert chapter_checks("   ") == []
