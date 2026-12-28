from api.novel_writing_store import (
    chapter_plan_uniqueness_problem, chapter_title_key, chapter_title_problem,
)


def test_duplicate_chapter_titles_are_rejected():
    used = ["圣堂前的对峙", "星纹的陷阱"]
    assert chapter_title_key(" 圣堂前的对峙！") == chapter_title_key("圣堂前的对峙")
    assert "重复" in chapter_title_problem("圣堂前的对峙", used)
    assert "高度相似" in chapter_title_problem("圣堂前的对峙（二）", used)
    assert chapter_title_problem("证人的转身", used) is None


def test_duplicate_chapter_theme_is_rejected():
    theme = "林守拙在公开听审中直面顾执礼的通敌指控，拒绝剑神残念借力破局，以凡躯承担风险"
    usage = {"titles": ["旧标题"], "themes": [theme]}
    problem = chapter_plan_uniqueness_problem("新标题", theme, usage)
    assert "主题" in problem and "重复" in problem
    assert chapter_plan_uniqueness_problem("新标题", "本章转向新的线索与代价", usage) is None


def test_similar_but_distinct_chapter_titles_allowed():
    used = ["测仪下的阴影"]
    assert chapter_title_problem("测仪后的阴影", used) is None
