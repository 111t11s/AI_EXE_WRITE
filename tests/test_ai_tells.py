"""AI 痕迹检测：确定性规则，能数出中文正文里的常见套路。"""

from api.ai_tells import level_for, scan, short_paragraphs, summary_line
from api.chapter_health import chapter_checks

AI_ISH = (
    "他缓缓走进院子。不是害怕，而是不甘。\n\n"
    "眼中闪过一丝慌乱，嘴角勾起一抹笑意。\n\n"
    "仿佛一切都慢了下来。\n\n"
    "这一刻，他明白了。\n\n"
    "总之，事情不会就这样结束。\n\n"
    "他顿时觉得，前所未有的疲惫涌了上来——他累了。\n\n"
    "他没有回头。\n\n"
    "他也没有说话。\n\n"
    "他知道，故事才刚刚开始。\n"
)
CLEAN = (
    "他把伞靠在门边，甩了甩袖子上的水。屋里没点灯，灶台还温着。\n\n"
    "「回来了？」阿婆在里屋问。\n\n"
    "「嗯。」他应了一声，把湿鞋踢到门槛外。\n\n"
    "锅里留着半碗粥，他端起来，坐在门槛上慢慢喝完。\n"
)


def test_scan_counts_ai_patterns():
    report = scan(AI_ISH)
    keys = {row["key"] for row in report["findings"]}
    assert {"contrast", "gesture", "simile", "adverb", "summary", "dash"} <= keys
    assert report["total"] >= 8
    assert report["per_1000"] > 0
    assert all(row["count"] >= 1 for row in report["findings"])
    assert report["findings"][0]["samples"]


def test_clean_text_has_no_findings():
    report = scan(CLEAN)
    assert report["total"] == 0
    assert report["findings"] == []
    assert summary_line(report) == "未发现明显的 AI 痕迹。"


def test_short_paragraphs():
    paragraphs = short_paragraphs(AI_ISH)
    assert len(paragraphs) >= 3


def test_level_thresholds():
    assert level_for({"per_1000": 2}) is None
    assert level_for({"per_1000": 7}) == "advise"
    assert level_for({"per_1000": 15}) == "fix"


def test_review_checks_report_ai_tells():
    checks = chapter_checks(AI_ISH * 3, word_count=1200)
    tells = [row for row in checks if row["code"] == "ai_tells"]
    assert tells and "减弱 AI 痕迹" in tells[0]["message"]
    assert chapter_checks(CLEAN * 6, word_count=1200) == [] or all(
        row["code"] != "ai_tells" for row in chapter_checks(CLEAN * 6, word_count=1200))
