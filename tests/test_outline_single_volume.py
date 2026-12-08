from sqlalchemy import func, insert, select, update

from agents import writing_agents as agents
from api.novel_tables import tables
from api.writing_schemas import (BeatDraft, ChapterPlan, ChapterPlanDraft, OutlineDraft,
                                 OutlineForeshadow, OutlineSuggestion, VolumeDraft)
from db.foreshadows import foreshadow
from db.foreshadow_chapters import foreshadow_chapter
from db.chapter_characters import chapter_character
from db.accounts import utcnow
from test_character_generation import novel  # noqa: F401 - pytest fixture


def artifact(volume_count=1):
    return OutlineDraft(
        summary="单卷主线", central_conflict="线索与代价", themes="信任",
        volumes=[VolumeDraft(title=f"第 {index + 1} 卷", summary="本卷摘要",
                             protagonist_goal="夺回线索", main_conflict="对手拦截",
                             climax="公开证据", ending_hook="新的追兵",
                             beats=[BeatDraft(title="追查", summary="主角追查旧票")])
                 for index in range(volume_count)])


def foreshadow_artifact():
    return OutlineDraft(
        summary="单卷主线", central_conflict="线索与代价", themes="信任",
        volumes=[VolumeDraft(title="第 1 卷", summary="本卷摘要",
                             protagonist_goal="夺回线索", main_conflict="对手拦截",
                             climax="公开证据", ending_hook="新的追兵",
                             beats=[BeatDraft(title="追查", summary="主角追查旧票")],
                             foreshadows=[
                                 OutlineForeshadow(title="旧船票日期", category="event", summary="日期指向事故",
                                                   payoff="拍卖会揭示日期与旧案同日", scope="旧港地下拍卖会与盐帮"),
                                 OutlineForeshadow(title="顾临舟的姓氏", category="identity", summary="与旧案有关",
                                                   payoff="卷二揭示其家族与旧案的牵连", scope="顾氏家族与新地图"),
                             ])])


def test_outline_generates_one_volume_with_user_theme(novel, monkeypatch):
    contexts = []

    def fake_generate(role, context, profile=None):
        assert role is agents.OUTLINE
        contexts.append(context)
        return artifact()

    monkeypatch.setattr(agents, "generate", fake_generate)
    response = novel["client"].post(
        f"/api/v1/writing/projects/{novel['project']}/outline",
        json={"volume_number": 2, "volume_theme": "旧船票指向旧港地下拍卖会"},
        headers=novel["headers"]["writer"])
    assert response.status_code == 201, response.text
    receipt = response.json()
    assert len(receipt["volume_ids"]) == 1
    assert contexts[0]["volume_plan"] == {"volume_number": 2, "theme": "旧船票指向旧港地下拍卖会"}
    with novel["engine"].begin() as connection:
        rows = connection.execute(select(tables["novel_outline_volume"]).where(
            tables["novel_outline_volume"].c.outline_id == receipt["outline_id"])).mappings().all()
    assert len(rows) == 1
    assert rows[0]["volume_number"] == 2
    assert rows[0]["title"] == "第 1 卷"


def test_outline_brief_check_retries_once_and_reports(novel, monkeypatch):
    brief = {
        "volume_number": 2, "function": "兑现", "theme": "验证旧票线索",
        "stages": [
            {"index": 1, "goal": "追查旧票", "obstacle": "盐帮拦截", "result": "拿到线索",
             "payoff": [], "hook": "追兵出现"},
            {"index": 2, "goal": "对上盐帮", "obstacle": "证据被毁", "result": "公开证据",
             "payoff": [], "hook": "新敌人"},
        ],
        "must_events": ["旧票日期被确认"],
        "must_not": ["主角死亡"],
    }
    contexts = []

    def fake_generate(role, context, profile=None):
        assert role is agents.OUTLINE
        contexts.append(context)
        if len(contexts) == 1:
            return OutlineDraft(
                summary="主线", central_conflict="冲突", themes="主题",
                volumes=[VolumeDraft(title="第 2 卷", summary="摘要", protagonist_goal="目标",
                                     main_conflict="冲突", climax="高潮", ending_hook="钩子",
                                     beats=[BeatDraft(title="追查", summary="主角追查旧票", stage_index=1)])])
        return OutlineDraft(
            summary="主线", central_conflict="冲突", themes="主题",
            volumes=[VolumeDraft(title="第 2 卷", summary="摘要", protagonist_goal="目标",
                                 main_conflict="冲突", climax="高潮", ending_hook="钩子",
                                 beats=[BeatDraft(title="确认日期", summary="旧票日期被确认", stage_index=1),
                                        BeatDraft(title="对上盐帮", summary="公开证据", stage_index=2)])])

    monkeypatch.setattr(agents, "generate", fake_generate)
    response = novel["client"].post(
        f"/api/v1/writing/projects/{novel['project']}/outline",
        json={"volume_number": 2, "volume_theme": "验证旧票", "brief": brief},
        headers=novel["headers"]["writer"])
    assert response.status_code == 201, response.text
    assert len(contexts) == 2
    assert contexts[0]["plan_brief"]["stages"][0]["goal"] == "追查旧票"
    check = response.json()["brief_check"]
    assert check["failed"] is False
    assert check["stage_covered"] == 2 and check["missing_events"] == []
    hint = contexts[1]["brief_violations"]
    assert "阶段2" in hint and "旧票日期被确认" in hint
    with novel["engine"].begin() as connection:
        row = connection.execute(select(tables["novel_outline_volume"]).where(
            tables["novel_outline_volume"].c.id == response.json()["volume_ids"][0])).mappings().one()
    assert row["plan_brief"] and "验证旧票线索" in row["plan_brief"]
    assert "brief_check" in row["plan_brief"]


def test_outline_rejects_multiple_volumes(novel, monkeypatch):
    monkeypatch.setattr(agents, "generate", lambda role, context, profile=None: artifact(2))

    def count():
        with novel["engine"].begin() as connection:
            return connection.scalar(select(func.count()).select_from(tables["novel_outline"]).where(
                tables["novel_outline"].c.project_id == novel["project"]))

    before = count()
    response = novel["client"].post(
        f"/api/v1/writing/projects/{novel['project']}/outline",
        json={"volume_number": 2, "volume_theme": "本卷主题"},
        headers=novel["headers"]["writer"])
    assert response.status_code == 502, response.text
    assert count() == before


def test_outline_saves_structure_without_foreshadow_planning(novel, monkeypatch):
    contexts = []

    def fake_generate(role, context, profile=None):
        contexts.append(context)
        return foreshadow_artifact()

    monkeypatch.setattr(agents, "generate", fake_generate)
    response = novel["client"].post(
        f"/api/v1/writing/projects/{novel['project']}/outline",
        json={"volume_number": 3, "volume_theme": "拍卖会", "plot_progression": "追查→拍卖会→暴露",
              "target_word_min": 20000, "target_word_max": 30000},
        headers=novel["headers"]["writer"])
    assert response.status_code == 201, response.text
    receipt = response.json()
    assert receipt["foreshadow_count"] == 0
    assert "min_foreshadows" not in contexts[0]["outline_plan"]
    with novel["engine"].begin() as connection:
        volume = connection.execute(select(tables["novel_outline_volume"]).where(
            tables["novel_outline_volume"].c.id == receipt["volume_ids"][0])).mappings().one()
        rows = connection.execute(select(foreshadow).where(
            foreshadow.c.planted_volume_id == receipt["volume_ids"][0])).mappings().all()
    assert volume["target_word_min"] == 20000
    assert volume["target_word_max"] == 30000
    assert volume["min_foreshadows"] == 0
    assert volume["plot_progression"] == "追查→拍卖会→暴露"
    assert rows == []


def test_outline_ignores_legacy_foreshadow_count(novel, monkeypatch):
    monkeypatch.setattr(agents, "generate", lambda role, context, profile=None: foreshadow_artifact())
    response = novel["client"].post(
        f"/api/v1/writing/projects/{novel['project']}/outline",
        json={"volume_number": 3, "volume_theme": "拍卖会", "min_foreshadows": 3,
              "foreshadow_categories": ["event"]},
        headers=novel["headers"]["writer"])
    assert response.status_code == 201, response.text
    assert response.json()["foreshadow_count"] == 0


def test_chapter_plan_summary_range_is_fifth_to_two_fifths():
    from api.novel_writing_api import chapter_plan_summary_problem, chapter_plan_summary_range
    from agents.writing_agents import chapter_plan_length_prompt

    limits = chapter_plan_summary_range({"target_word_min": 30000, "target_word_max": 30000}, 10)
    assert limits == {"min_chars": 600, "max_chars": 1200, "chapter_words": 3000}
    assert chapter_plan_summary_problem("字" * 599, limits)
    assert chapter_plan_summary_problem("字" * 600, limits) is None
    assert chapter_plan_summary_problem("字" * 1201, limits)
    assert chapter_plan_summary_range({}, 10) is None
    prompt = chapter_plan_length_prompt(limits)
    assert "600—1200 字" in prompt and "1/5—2/5" in prompt


def test_chapter_plan_assigns_volume_foreshadows(novel, monkeypatch):
    volume_id, outline_id, project = novel["volume"], novel["outline"], novel["project"]
    with novel["engine"].begin() as connection:
        foreshadow_id = connection.execute(insert(foreshadow).values(
            project_id=project, title="旧船票日期", category="event", status="planned", source="outline",
            summary="日期指向事故", details="", planted_outline_id=outline_id, planted_volume_id=volume_id,
            created_at=utcnow(), updated_at=utcnow())).inserted_primary_key[0]

    def fake_generate(role, context, profile=None):
        assert context["foreshadows"][0]["id"] == foreshadow_id
        return ChapterPlanDraft(chapters=[
            ChapterPlan(title="旧票", summary="主角发现日期\n伏笔：二次埋下旧票日期",
                        foreshadow_ids=[foreshadow_id]),
            ChapterPlan(title="旧票之二", summary="日期再次出现", foreshadow_ids=[foreshadow_id])])

    monkeypatch.setattr(agents, "generate", fake_generate)
    response = novel["client"].post(
        f"/api/v1/writing/volumes/{volume_id}/chapter-plan",
        json={"start_chapter": 1, "chapter_count": 1}, headers=novel["headers"]["writer"])
    assert response.status_code == 201, response.text
    assert response.json()["foreshadow_count"] == 1
    with novel["engine"].begin() as connection:
        row = connection.execute(select(foreshadow).where(foreshadow.c.id == foreshadow_id)).mappings().one()
        links = connection.execute(select(foreshadow_chapter.c.chapter_id).where(
            foreshadow_chapter.c.foreshadow_id == foreshadow_id).order_by(
            foreshadow_chapter.c.sort_order)).scalars().all()
        chapter_row = connection.execute(select(tables["novel_chapter"]).where(
            tables["novel_chapter"].c.id == response.json()["chapters"][0]["chapter_id"])).mappings().one()
    assert "伏笔：" not in chapter_row["summary"] and chapter_row["summary"] == "主角发现日期"
    assert row["status"] == "planted" and row["planted_chapter_id"] == response.json()["chapters"][-1]["chapter_id"]
    assert links == [item["chapter_id"] for item in response.json()["chapters"]]


def test_chapter_plan_can_leave_existing_foreshadows_unassigned(novel, monkeypatch):
    volume_id, outline_id, project = novel["volume"], novel["outline"], novel["project"]
    with novel["engine"].begin() as connection:
        connection.execute(insert(foreshadow).values(
            project_id=project, title="旧船票日期", category="event", status="planned", source="outline",
            summary="日期指向事故", details="", planted_outline_id=outline_id, planted_volume_id=volume_id,
            created_at=utcnow(), updated_at=utcnow()))
    monkeypatch.setattr(agents, "generate", lambda role, context, profile=None: ChapterPlanDraft(
        chapters=[ChapterPlan(title="旧票", summary="内容：主角发现旧票。\n【起：目标“查清旧案”，阻碍“线索断裂”】")]))
    response = novel["client"].post(
        f"/api/v1/writing/volumes/{volume_id}/chapter-plan",
        json={"start_chapter": 1, "chapter_count": 1}, headers=novel["headers"]["writer"])
    assert response.status_code == 201, response.text
    assert response.json()["foreshadow_count"] == 0


def test_chapter_plan_writes_new_foreshadows_and_consumes_existing(novel, monkeypatch):
    volume_id, outline_id, project = novel["volume"], novel["outline"], novel["project"]
    with novel["engine"].begin() as connection:
        existing_id = connection.execute(insert(foreshadow).values(
            project_id=project, title="旧船票日期", category="event", status="planted", source="outline",
            summary="日期指向事故", details="", planted_outline_id=outline_id, planted_volume_id=volume_id,
            created_at=utcnow(), updated_at=utcnow())).inserted_primary_key[0]

    def fake_generate(role, context, profile=None):
        assert role is agents.PLAN
        return ChapterPlanDraft(chapters=[
            ChapterPlan(title="雪地跪辱",
                        summary="内容：少年在雪地受辱，胸口的黑石第一次发热。\n【起：目标“生存”，阻碍“羞辱”，通过“黑石细节”强化冲突】",
                        new_foreshadows=[OutlineForeshadow(
                            title="黑石感应情绪", category="ability", summary="黑石会在主角情绪剧烈时发热",
                            details="贴身黑石第一次出现温度变化", payoff="后续解释黑石与情绪的关系",
                            scope="主角的成长线与金手指")]),
            ChapterPlan(title="旧票回收", summary="内容：旧票日期与旧案对上。\n【合：旧案线索回收】",
                        consume_foreshadow_ids=[existing_id])])

    monkeypatch.setattr(agents, "generate", fake_generate)
    response = novel["client"].post(
        f"/api/v1/writing/volumes/{volume_id}/chapter-plan",
        json={"start_chapter": 1}, headers=novel["headers"]["writer"])
    assert response.status_code == 201, response.text
    receipt = response.json()
    assert receipt["foreshadow_count"] == 2
    with novel["engine"].begin() as connection:
        rows = connection.execute(select(foreshadow).where(
            foreshadow.c.project_id == project).order_by(foreshadow.c.id)).mappings().all()
        created = next(row for row in rows if row["title"] == "黑石感应情绪")
        consumed = next(row for row in rows if row["id"] == existing_id)
        links = connection.execute(select(foreshadow_chapter.c.foreshadow_id, foreshadow_chapter.c.chapter_id).where(
            foreshadow_chapter.c.foreshadow_id.in_([created["id"], existing_id]))).mappings().all()
    assert created["source"] == "chapter" and created["status"] == "planted"
    assert created["planted_chapter_id"] == receipt["chapters"][0]["chapter_id"]
    assert consumed["status"] == "consumed"
    assert consumed["consumed_chapter_id"] == receipt["chapters"][1]["chapter_id"]
    assert len(links) == 2


def test_chapter_plan_allocates_supporting_cast(novel, monkeypatch):
    volume_id = novel["volume"]
    character_id = novel["create"]("characters", project_id=novel["project"], name="舟客",
                                   role="配角", summary="渡口向导")
    novel["create"]("volume-characters", volume_id=volume_id, character_id=character_id, scenes="带路过河")
    monkeypatch.setattr(agents, "generate", lambda role, context, profile=None: ChapterPlanDraft(
        chapters=[ChapterPlan(title="渡河", summary="舟客带主角过河", character_ids=[character_id])]))
    response = novel["client"].post(
        f"/api/v1/writing/volumes/{volume_id}/chapter-plan",
        json={"start_chapter": 1, "chapter_count": 1}, headers=novel["headers"]["writer"])
    assert response.status_code == 201, response.text
    chapter_id = response.json()["chapters"][0]["chapter_id"]
    with novel["engine"].begin() as connection:
        rows = connection.execute(select(chapter_character).where(
            chapter_character.c.chapter_id == chapter_id)).mappings().all()
    assert [row["character_id"] for row in rows] == [character_id]


def test_outline_suggest_reads_previous_volume_and_chapter_plan(novel, monkeypatch):
    captured = {}
    novel["create"]("chapters", project_id=novel["project"], volume_id=novel["volume"],
                   chapter_number=1, title="上卷终章", summary="主角在雪岭夺回旧票，但发现幕后还有第三股势力。",
                   status="planned")

    def fake_generate(role, context, profile=None):
        assert role is agents.OUTLINE_SUGGESTER
        captured["previous"] = context["previous_volume"]
        captured["chapters"] = context["previous_chapter_plan"]
        return OutlineSuggestion(volume_theme="主角追查第三股势力，进入旧港地下拍卖会，",
                                 plot_progression="前半卷追查旧票来源；中段进入拍卖会；卷末夺回线索但暴露身份。",
                                 rationale="承接上卷结尾")

    monkeypatch.setattr(agents, "generate", fake_generate)
    response = novel["client"].post(
        f"/api/v1/writing/projects/{novel['project']}/outline/suggest",
        json={"volume_number": 2, "target_word_min": 30000, "target_word_max": 50000},
        headers=novel["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert response.json()["volume_theme"].startswith("主角追查")
    assert captured["previous"]["volume_number"] == 1
    assert captured["chapters"][0]["summary"].startswith("主角在雪岭")


def test_chapter_plan_accepts_character_outside_volume_cast(novel, monkeypatch):
    volume_id = novel["volume"]
    character_id = novel["create"]("characters", project_id=novel["project"], name="未入卷角色",
                                   role="配角", summary="暂时没有分配到本卷戏份")
    monkeypatch.setattr(agents, "generate", lambda role, context, profile=None: ChapterPlanDraft(
        chapters=[ChapterPlan(title="意外相遇", summary="未入卷角色在渡口出现", character_ids=[character_id])]))
    response = novel["client"].post(
        f"/api/v1/writing/volumes/{volume_id}/chapter-plan",
        json={"start_chapter": 1}, headers=novel["headers"]["writer"])
    assert response.status_code == 201, response.text
    with novel["engine"].begin() as connection:
        linked = connection.execute(select(chapter_character.c.character_id).where(
            chapter_character.c.chapter_id == response.json()["chapters"][0]["chapter_id"])).scalars().all()
    assert linked == [character_id]
