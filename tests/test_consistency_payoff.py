"""伏笔回收的双重核对：识别预埋章节、放开其引文校验、并说明辅助范围。"""

import pytest

from api.novel_consistency_api import MAX_PAYOFF_PAIRS, payoff_pairs, validate_report
from api.writing_schemas import ConsistencyReport


def foreshadow(**overrides):
    row = dict(id=7, title="旧礼单", category="item", status="planted",
               summary="旧礼单藏在旧箱底，写着当年送入宫中的药材",
               planted_chapter_id=9, consumed_chapter_id=10)
    row.update(overrides)
    return row


def test_payoff_pair_needs_payoff_inside_and_setup_outside():
    pairs = payoff_pairs([foreshadow()], [10])
    assert [pair["foreshadow_id"] for pair in pairs] == [7]
    assert pairs[0]["planted_chapter_id"] == 9 and pairs[0]["consumed_chapter_id"] == 10
    # 预埋章节本身也在选择范围内时不做双重核对
    assert payoff_pairs([foreshadow()], [9, 10]) == []
    # 没有回收章节或没有预埋章节时不产生配对
    assert payoff_pairs([foreshadow(consumed_chapter_id=None)], [10]) == []
    assert payoff_pairs([foreshadow(planted_chapter_id=None)], [10]) == []
    assert payoff_pairs([], [10]) == []


def test_payoff_pairs_are_deduped_and_capped():
    rows = [foreshadow(id=index, planted_chapter_id=100 + index) for index in range(MAX_PAYOFF_PAIRS + 4)]
    assert len(payoff_pairs(rows, [10])) == MAX_PAYOFF_PAIRS
    duplicate = [foreshadow(), foreshadow()]
    assert len(payoff_pairs(duplicate, [10])) == 1


def issue(chapter_id, quote):
    return {
        "severity": "major", "category": "continuity", "title": "伏笔回收与预埋设定不一致",
        "evidence": [{"chapter_id": chapter_id, "quote": quote}],
        "basis": {"kind": "foreshadow", "record_id": 7, "field": "summary",
                  "quote": "旧礼单藏在旧箱底"},
        "explanation": "回收时的药材来源与预埋时写明的记录不一致。",
        "suggestion": "把回收段落改回与旧礼单一致的药材名。",
    }


@pytest.fixture
def context():
    chapter = {"project_id": 1, "volume_id": 5, "summary": "", "status": "draft"}
    return {
        "project": {"id": 1, "title": "书", "genre": "都市", "setting": "现代", "tone": "轻松",
                    "premise": "", "protagonist_goal": "目标", "target_length": "长篇"},
        "outline": {"id": 2, "version_no": 1, "summary": "概要", "central_conflict": "冲突", "themes": "主题"},
        "world": {"id": 3, "title": "世界", "era": "", "summary": "世界概要", "history": "",
                  "rules": "规则", "cultures": ""},
        "characters": [{"id": 4, "name": "姜昭", "role": "主角", "summary": "", "goal": "",
                        "motivation": "", "abilities": "", "weakness": "", "character_arc": "",
                        "status": "active", "first_appearance_chapter": 1, "faction_id": None}],
        "character_relationships": [],
        "volumes": [{"id": 5, "volume_number": 1, "title": "第一卷", "summary": "",
                     "protagonist_goal": "", "main_conflict": "", "climax": "", "ending_hook": "",
                     "plot_progression": "", "target_word_min": 0, "target_word_max": 0,
                     "beats": [], "cast": []}],
        "selected_chapters": [{"id": 10, "chapter_number": 2, "title": "回收",
                               "content": "姜昭翻出旧礼单，药材是云母。", **chapter}],
        "payoff_chapters": [{"id": 9, "chapter_number": 1, "title": "预埋",
                             "content": "旧礼单藏在旧箱底，写着当年送入宫中的药材是茯神。", **chapter}],
        "foreshadows": [dict(foreshadow(), details="", planted_volume_id=None, consumed_volume_id=None,
                             planted_outline_id=None, consumed_outline_id=None)],
        "region": [], "power_system": [], "power_ranks": [], "cheat_system": [], "faction": [],
        "scope_notes": [],
    }


def test_evidence_from_setup_chapter_is_accepted_with_a_limit_note(context):
    report = ConsistencyReport(verdict="drifted", summary="前后不一致",
                               issues=[issue(9, "药材是茯神")], limitations=[])
    cleaned, references = validate_report(report, context)
    assert cleaned.verdict == "drifted"
    assert len(cleaned.issues) == 1
    assert any("预埋章节" in item and "第 1 章" in item for item in cleaned.limitations)
    assert references[0]["kind"] == "foreshadow"


def test_evidence_outside_both_ranges_is_dropped(context):
    report = ConsistencyReport(verdict="drifted", summary="前后不一致",
                               issues=[issue(99, "药材是茯神")], limitations=[])
    cleaned, _ = validate_report(report, context)
    assert cleaned.issues == []
    assert cleaned.verdict == "insufficient"
    assert any("无法逐字核对" in item for item in cleaned.limitations)
