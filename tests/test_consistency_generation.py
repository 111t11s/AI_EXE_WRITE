"""Explicit selection, verified citations, isolation and read-only review."""

import asyncio
import json
import threading
from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from openai import OpenAI
from sqlalchemy import text

from agents import writing_agents as agents
from agents.llm_streaming import emit_generation_event
from agents.mcp.server import create_server
from agents.mcp.worldbuilding import NovelToolError
from api import novel_writing_api as writing
from api import generation_jobs
from api import novel_consistency_api as consistency_api
from api.character_progress import body_hash
from api.novel_writing_store import load_chapter_check_state
from api.writing_schemas import (ChapterContentDraft, ChapterConformanceIssue, ChapterConformanceReport,
                                 ConsistencyChunkFact, ConsistencyChunkReport,
                                 ConsistencyIssue, ConsistencyReceipt, ConsistencyReport, EntityDiscoveryReport)
from api.writing_schemas import WritingInput
from core.config import Settings
from core.identity import AUTH_TOKEN
from db import generation_jobs as job_db
from db.character_progress import character_progress
from test_character_generation import novel
from main import app


generate_agent = agents.generate


@pytest.fixture
def selection(novel, monkeypatch):
    create = novel["create"]
    character = create("characters", project_id=novel["project"], name="林川", role="主角",
                       summary="谨慎的寻脉者", personality="谨慎，不伤害无辜", abilities="只能感知水脉，不能凭空造水")
    ids = []
    for number in (1, 2, 3, 4):
        ids.append(create("chapters", project_id=novel["project"], volume_id=novel["volume"], chapter_number=number,
                          title=f"行舟{number}", summary="渡河寻脉", status="draft",
                          content="林川凭空造出河流。" if number == 1 else f"第{number}章正文，仅选中时可读取。"))
    novel.update(character=character, chapter_ids=ids, path=f'/api/v1/writing/projects/{novel["project"]}/consistency')
    novel["payload"] = {"outline_id": novel["outline"], "chapter_ids": [ids[3], ids[0]]}
    monkeypatch.setattr(agents, "generate", lambda role, context, profile=None: report(novel))
    return novel


def report(data):
    return ConsistencyReport(verdict="drifted", summary="主角能力偏离人物档案", limitations=[], issues=[{
        "severity": "major", "category": "character", "title": "凭空造水超出能力边界",
        "evidence": [{"chapter_id": data["chapter_ids"][0], "quote": "林川凭空造出河流。"}],
        "basis": {"kind": "character", "record_id": data["character"], "field": "abilities", "quote": "不能凭空造水"},
        "explanation": "人物档案明确禁止凭空造水，正文未给出能力成长依据。", "suggestion": "改为感知并引导已有河水。",
    }])


def snapshot(data):
    with data["engine"].connect() as connection:
        return {name: [tuple(row) for row in connection.execute(text(f"SELECT * FROM {name} ORDER BY id"))]
                for name in ("novel_project", "novel_world", "novel_character", "novel_outline", "novel_outline_volume", "novel_chapter")}


def test_review_reads_only_selected_bodies_and_all_reference_material(selection, monkeypatch):
    data, seen = selection, []
    before = snapshot(data)

    def generate(role, context, profile=None):
        if role is agents.ENTITY_DISCOVERY:
            return EntityDiscoveryReport()
        assert role == agents.CONSISTENCY and role.tools == ()
        assert [row["chapter_number"] for row in context["selected_chapters"]] == [1, 4]
        assert context["outline"]["id"] == data["outline"]
        assert context["volumes"][0]["beats"][0]["title"] == "渡河"
        assert context["characters"][0]["abilities"] == "只能感知水脉，不能凭空造水"
        assert "第2章正文" not in json.dumps(context, ensure_ascii=False)
        assert "第3章正文" not in json.dumps(context, ensure_ascii=False)
        seen.append(context)
        return report(data)

    monkeypatch.setattr(agents, "generate", generate)
    response = data["client"].post(data["path"], json=data["payload"], headers=data["headers"]["writer"])
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["verdict"] == "drifted" and result["outline_version"] == 1
    assert [row["chapter_number"] for row in result["chapters"]] == [1, 4]
    assert any("不连续" in note for note in result["limitations"])
    assert result["references"] == [{"kind": "character", "record_id": data["character"], "label": "林川"}]
    assert len(seen) == 1 and snapshot(data) == before
    materials = {(row["kind"], row["record_id"]) for row in result["reference_materials"]}
    assert {("outline", data["outline"]), ("volume", data["volume"]), ("character", data["character"])} <= materials
    assert {row["kind"] for row in result["reference_materials"]} >= {"plot_beat", "world", "power_system", "power_rank", "faction"}
    assert not any(row["kind"] == "chapter" for row in result["reference_materials"])


def test_auto_scope_covers_all_written_chapters_under_same_outline(selection):
    data = selection
    create = data["create"]
    create("chapters", project_id=data["project"], volume_id=data["volume"], chapter_number=5,
           title="空白章", summary="", content="")
    other_outline = create("outlines", project_id=data["project"], version_no=2,
                           summary="另一版", central_conflict="冲突")
    other_volume = create("outline-volumes", outline_id=other_outline, volume_number=1,
                          title="另一卷", summary="卷摘要")
    create("chapters", project_id=data["project"], volume_id=other_volume, chapter_number=99,
           title="另一版章", summary="", content="另一版正文。")
    outline_id, chapter_ids = consistency_api.auto_consistency_scope(
        data["engine"], data["project"], data["chapter_ids"][0])
    assert outline_id == data["outline"]
    assert chapter_ids == data["chapter_ids"]


def test_auto_job_uses_all_chapters_without_selection_limit(selection, monkeypatch):
    data = selection
    for number in range(5, 22):
        data["create"]("chapters", project_id=data["project"], volume_id=data["volume"],
                       chapter_number=number, title=f"行舟{number}", summary="渡河寻脉",
                       content=f"第{number}章正文。")
    seen = {}

    async def fake_check(project_id, payload, user, engine, *, auto=False, discover=True, incremental=False):
        seen.update(project_id=project_id, outline_id=payload.outline_id,
                    chapter_ids=list(payload.chapter_ids), auto=auto, discover=discover)
        return SimpleNamespace(issues=[], job_id=None,
                               model_copy=lambda update=None: SimpleNamespace(issues=[], job_id=None))

    monkeypatch.setattr(consistency_api, "check_consistency", fake_check)
    account_id = data["client"].get("/api/v1/auth/me", headers=data["headers"]["writer"]).json()["id"]

    async def run():
        job = await consistency_api.start_auto_consistency(
            data["project"], data["chapter_ids"][0], SimpleNamespace(id=account_id), data["engine"])
        assert job is not None
        await generation_jobs.store.wait(job)
        return job

    job = asyncio.run(run())
    assert seen["auto"] is True and seen["outline_id"] == data["outline"]
    assert seen["discover"] is False
    assert len(seen["chapter_ids"]) == 21
    assert set(range(1, 22)) == {
        row["chapter_number"] for row in data["client"].get(
            "/api/v1/chapters", params={"project_id": data["project"], "limit": 100},
            headers=data["headers"]["writer"]).json()["items"]
    }
    assert len(job.request["chapter_ids"]) == 21


def test_auto_consistency_job_runs_whole_outline_with_real_check(selection, monkeypatch):
    data = selection
    seen_roles = []

    def generate(role, context, profile=None):
        seen_roles.append(role)
        return report(data)

    monkeypatch.setattr(agents, "generate", generate)
    account_id = data["client"].get("/api/v1/auth/me", headers=data["headers"]["writer"]).json()["id"]
    token = data["headers"]["writer"]["Authorization"].split()[1]

    async def run():
        token_context = AUTH_TOKEN.set(token)
        try:
            job = await consistency_api.start_auto_consistency(
                data["project"], data["chapter_ids"][0], SimpleNamespace(id=account_id), data["engine"])
            assert job is not None
            return await generation_jobs.store.wait(job)
        finally:
            AUTH_TOKEN.reset(token_context)

    result = asyncio.run(run())
    assert [row["chapter_number"] for row in result["chapters"]] == [1, 2, 3, 4]
    assert result["verdict"] == "drifted"
    assert (job_id := result.get("job_id"))
    assert job_id
    assert agents.ENTITY_DISCOVERY not in seen_roles


def test_chapter_discovery_updates_archive_without_touching_misc(selection, monkeypatch):
    data = selection
    evidence = {"chapter_id": data["chapter_ids"][1], "quote": "第2章正文，仅选中时可读取。"}
    calls = []

    def generate(role, context, profile=None):
        calls.append(role)
        assert role is agents.ENTITY_DISCOVERY
        assert len(context["chapters"]) == 1
        return EntityDiscoveryReport(
            characters=[{"name": "舟客", "role": "向导", "summary": "渡口的舟客。", "evidence": [evidence]}],
            factions=[{"name": "新渡口势力", "summary": "渡口的新势力。", "evidence": [evidence]}],
            misc_notes=[{"note_type": "event", "title": "渡口旧票", "summary": "旧票线索。",
                         "evidence": [evidence]}])

    monkeypatch.setattr(agents, "generate", generate)
    account_id = data["client"].get("/api/v1/auth/me", headers=data["headers"]["writer"]).json()["id"]
    token = data["headers"]["writer"]["Authorization"].split()[1]

    async def run():
        token_context = AUTH_TOKEN.set(token)
        try:
            return await consistency_api.discover_chapter_entities(
                data["project"], data["chapter_ids"][1], SimpleNamespace(id=account_id), data["engine"])
        finally:
            AUTH_TOKEN.reset(token_context)

    result = asyncio.run(run())
    assert calls == [agents.ENTITY_DISCOVERY]
    assert result["misc"] == 0
    with data["engine"].connect() as connection:
        character_names = {row[0] for row in connection.execute(text(
            "SELECT name FROM novel_character WHERE project_id=:project"), {"project": data["project"]})}
        faction_names = {row[0] for row in connection.execute(text(
            "SELECT name FROM novel_faction WHERE world_id=:world"), {"world": data["world"]})}
        misc_titles = {row[0] for row in connection.execute(text(
            "SELECT title FROM novel_misc_note WHERE project_id=:project"), {"project": data["project"]})}
    assert "舟客" in character_names
    assert "新渡口势力" not in faction_names
    assert "渡口旧票" not in misc_titles


def test_incremental_plan_and_merge_keep_unchanged_issues(selection):
    data = selection
    account_id = data["client"].get("/api/v1/auth/me", headers=data["headers"]["writer"]).json()["id"]
    chapter_ids = data["chapter_ids"]
    now = datetime.now(timezone.utc)

    def current_fingerprints(ids):
        with data["engine"].connect() as connection:
            rows = connection.execute(text(
                "SELECT id, project_id, volume_id, chapter_number, title, summary, content, status "
                "FROM novel_chapter WHERE project_id=:project"), {"project": data["project"]}).mappings().all()
        wanted = {int(chapter_id) for chapter_id in ids}
        return {str(row["id"]): consistency_api.chapter_fingerprint(dict(row))
                for row in rows if int(row["id"]) in wanted}

    fingerprints = current_fingerprints(chapter_ids)
    baseline_issue = {
        "severity": "minor", "category": "continuity", "title": "旧问题仍在第 4 章",
        "evidence": [{"chapter_id": chapter_ids[3], "quote": "第4章正文，仅选中时可读取。"}],
        "basis": {"kind": "character", "record_id": data["character"], "field": "abilities",
                  "quote": "不能凭空造水"},
        "explanation": "旧问题说明。", "suggestion": "旧问题建议。",
    }
    baseline_result = {
        "verdict": "drifted", "summary": "基线报告", "issues": [baseline_issue], "limitations": [],
        "chapters": [{"chapter_id": cid, "chapter_number": number, "title": f"行舟{number}"}
                     for number, cid in enumerate(chapter_ids, 1)],
        "chapter_fingerprints": fingerprints, "references": [], "reference_materials": [],
        "project_id": data["project"], "outline_id": data["outline"], "outline_version": 1,
        "checked_at": now.isoformat(), "job_id": "baseline-auto",
    }
    baseline_job = generation_jobs.GenerationJob(
        id="baseline-auto", account_id=account_id, key="consistency:auto:baseline",
        kind="consistency", title="自动一致性核对 · 4 章", project_id=data["project"],
        resource_id=str(data["outline"]), status="completed", message="生成已完成",
        request={"auto": True, "auto_mode": "full", "outline_id": data["outline"]},
        result=baseline_result, created_at=now, finished_at=now)
    job_db.save_values(data["engine"], job_db.snapshot(baseline_job))

    with data["engine"].begin() as connection:
        connection.execute(text("UPDATE novel_chapter SET content=:content WHERE id=:id"),
                           {"content": "第2章正文已变。", "id": chapter_ids[1]})
    plan = consistency_api.auto_consistency_plan(data["engine"], data["project"], chapter_ids[0])
    assert plan["mode"] == "incremental"
    assert consistency_api.auto_consistency_due(
        data["engine"], data["project"], chapter_ids[0]) is False
    assert plan["changed_chapter_ids"] == [chapter_ids[1]]
    assert plan["scope_chapter_ids"] == chapter_ids[:3]
    # 强制全量时不受局部范围与基线影响。
    full_plan = consistency_api.auto_consistency_plan(
        data["engine"], data["project"], chapter_ids[0], force_full=True)
    assert full_plan["mode"] == "full" and full_plan["scope_chapter_ids"] == chapter_ids

    new_issue = ConsistencyIssue.model_validate({
        "severity": "major", "category": "character", "title": "新问题在第 2 章",
        "evidence": [{"chapter_id": chapter_ids[1], "quote": "第2章正文已变。"}],
        "basis": {"kind": "character", "record_id": data["character"], "field": "abilities",
                  "quote": "不能凭空造水"},
        "explanation": "新问题说明。", "suggestion": "新问题建议。",
    })
    report = ConsistencyReceipt(
        verdict="drifted", summary="本次增量报告", issues=[new_issue], limitations=[],
        project_id=data["project"], outline_id=data["outline"], outline_version=1,
        checked_at=now.isoformat(), chapters=[{"chapter_id": cid, "chapter_number": number,
                                               "title": f"行舟{number}"}
                                              for number, cid in enumerate(chapter_ids[:3], 1)],
        references=[{"kind": "character", "record_id": data["character"], "label": "林川"}],
        reference_materials=[], chapter_fingerprints=current_fingerprints(chapter_ids[:3]), job_id="new")
    merged = consistency_api.merge_incremental_auto_report(
        report, baseline_result, chapter_ids[:3], chapter_ids, "baseline-auto")
    assert merged.auto_scope == "incremental" and merged.baseline_job_id == "baseline-auto"
    assert len(merged.issues) == 2 and len(merged.chapters) == 4
    assert {issue.evidence[0].chapter_id for issue in merged.issues} == {chapter_ids[1], chapter_ids[3]}
    assert str(chapter_ids[3]) in merged.chapter_fingerprints
    assert merged.audited_chapter_ids == chapter_ids[:3]
    with data["engine"].begin() as connection:
        for chapter_id in (chapter_ids[0], chapter_ids[2]):
            connection.execute(text("UPDATE novel_chapter SET content=:content WHERE id=:id"),
                               {"content": f"变更后的章节 {chapter_id}", "id": chapter_id})
    assert consistency_api.auto_consistency_due(
        data["engine"], data["project"], chapter_ids[0]) is True


def test_auto_consistency_coalesces_active_job_and_runs_one_followup(selection, monkeypatch):
    data = selection
    account_id = data["client"].get("/api/v1/auth/me", headers=data["headers"]["writer"]).json()["id"]
    release = None
    started = None

    async def run():
        nonlocal release, started
        release = asyncio.Event()
        started = asyncio.Event()

        async def fake_check(project_id, payload, user, engine, *, auto=False, discover=True,
                             incremental=False):
            started.set()
            await release.wait()
            return SimpleNamespace(issues=[], job_id=None,
                                   model_copy=lambda update=None: SimpleNamespace(issues=[], job_id=None))

        monkeypatch.setattr(consistency_api, "check_consistency", fake_check)
        first = await consistency_api.start_auto_consistency(
            data["project"], data["chapter_ids"][0], SimpleNamespace(id=account_id), data["engine"])
        assert first is not None
        await started.wait()
        second = await consistency_api.start_auto_consistency(
            data["project"], data["chapter_ids"][1], SimpleNamespace(id=account_id), data["engine"])
        assert second.id == first.id
        assert (data["project"], data["outline"]) in consistency_api.AUTO_CONSISTENCY_PENDING
        release.set()
        await generation_jobs.store.wait(first)
        followup = None
        for _ in range(50):
            followup = next((job for job in generation_jobs.store.jobs.values()
                             if job.id != first.id and job.request and job.request.get("auto")), None)
            if followup is not None:
                break
            await asyncio.sleep(0.02)
        assert followup is not None
        await generation_jobs.store.wait(followup)
        assert (data["project"], data["outline"]) not in consistency_api.AUTO_CONSISTENCY_PENDING

    asyncio.run(run())


def test_full_archives_relationship_pagination_and_other_project_isolation(selection, monkeypatch):
    data = selection
    long_background = "原始经历" * 400 + "不能泄露渡口秘密"
    data["client"].patch(f'/api/v1/characters/{data["character"]}', json={"background": long_background},
                         headers=data["headers"]["writer"]).raise_for_status()
    companion = data["create"]("characters", project_id=data["project"], name="舟客", role="向导", summary="渡河的伙伴")
    for number in range(101):
        data["create"]("character-relationships", source_character_id=companion, target_character_id=data["character"],
                       relationship_type=f"关系{number}", description=f"第{number}次同行", changed_at_chapter=1)
    cast = data["create"]("volume-characters", volume_id=data["volume"], character_id=companion, scenes="引导林川渡河")
    foreign = data["create"]("projects", title="其他小说", genre="都市", setting="现代", tone="轻松", target_length="短篇", protagonist_goal="生活")
    foreign_ids = [data["create"]("characters", project_id=foreign, name=name, role="配角", summary="不应读取") for name in ("外部甲", "外部乙")]
    data["create"]("character-relationships", source_character_id=foreign_ids[0], target_character_id=foreign_ids[1],
                   relationship_type="秘密关系", description="不应出现在核对资料中")

    def generate(role, context, profile=None):
        assert "long_background" not in json.dumps(context, ensure_ascii=False)
        assert next(row for row in context["characters"] if row["id"] == data["character"])["abilities"]
        assert len(context["character_relationships"]) <= 30
        assert len(json.dumps(context, ensure_ascii=False)) < 45_000
        assert all(row["source_character_id"] == companion for row in context["character_relationships"])
        assert context["volumes"][0]["cast"][0]["id"] == cast
        assert "不应出现在核对资料中" not in json.dumps(context, ensure_ascii=False)
        return report(data)

    monkeypatch.setattr(agents, "generate", generate)
    response = data["client"].post(data["path"], json=data["payload"], headers=data["headers"]["writer"])
    assert response.status_code == 200, response.text
    materials = response.json()["reference_materials"]
    assert len([row for row in materials if row["kind"] == "character_relationship"]) == 101
    assert any(row["kind"] == "volume_character" and "舟客" in row["label"] for row in materials)


@pytest.mark.parametrize("kind,field,quote", [
    ("power_system", "limitations", "不可无中生水"),
    ("power_rank", "capabilities", "感知水流"),
    ("faction", "summary", "护送旅人"),
    ("region", "description", "渡口禁止建坝"),
    ("cheat_system", "costs", "每次耗尽灵气"),
    ("character_relationship", "description", "两人是同行伙伴"),
    ("volume_character", "scenes", "本卷负责引路"),
])
def test_related_archives_are_validated_as_real_citation_sources(selection, monkeypatch, kind, field, quote):
    data = selection
    data["create"]("regions", world_id=data["world"], name="渡口", description="渡口禁止建坝")
    data["create"]("cheat-systems", world_id=data["world"], name="听水", cheat_type="感知", costs="每次耗尽灵气")
    companion = data["create"]("characters", project_id=data["project"], name="舟客", role="向导", summary="渡河的伙伴")
    data["create"]("character-relationships", source_character_id=data["character"], target_character_id=companion,
                   relationship_type="伙伴", description="两人是同行伙伴")
    data["create"]("volume-characters", volume_id=data["volume"], character_id=companion, scenes="本卷负责引路")

    def generate(role, context, profile=None):
        row = (context["character_relationships"][0] if kind == "character_relationship" else
               context["volumes"][0]["cast"][0] if kind == "volume_character" else
               context["power_ranks" if kind == "power_rank" else kind][0])
        value = report(data).model_dump()
        value["issues"][0]["basis"] = {"kind": kind, "record_id": row["id"], "field": field, "quote": quote}
        return ConsistencyReport.model_validate(value)

    monkeypatch.setattr(agents, "generate", generate)
    response = data["client"].post(data["path"], json=data["payload"], headers=data["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert response.json()["references"][0]["kind"] == kind


def test_archive_read_failure_stops_before_model_instead_of_guessing(selection, monkeypatch):
    data, calls = selection, []
    original = writing.call_novel_tool

    async def unavailable(session, name, arguments):
        if name == "list_novel_character_relationship":
            raise NovelToolError(name)
        return await original(session, name, arguments)

    monkeypatch.setattr(writing, "call_novel_tool", unavailable)
    monkeypatch.setattr(agents, "generate", lambda *args: calls.append(args))
    response = data["client"].post(data["path"], json=data["payload"], headers=data["headers"]["writer"])
    assert response.status_code == 503, response.text
    assert calls == []


@pytest.mark.parametrize("problem", ["same_chapter", "workflow_status", "character_without_archive"])
def test_self_citations_and_workflow_metadata_are_ignored(selection, monkeypatch, problem):
    data = selection
    value = report(data).model_dump()
    issue = value["issues"][0]
    if problem == "workflow_status":
        issue["basis"] = {"kind": "outline", "record_id": data["outline"], "field": "status", "quote": "draft"}
    else:
        issue["category"] = "continuity" if problem == "same_chapter" else "character"
        chapter_index = 0 if problem == "same_chapter" else 3
        issue["basis"] = {"kind": "chapter", "record_id": data["chapter_ids"][chapter_index], "field": "content",
                          "quote": "林川凭空造出河流。" if chapter_index == 0 else "第4章正文"}
    monkeypatch.setattr(agents, "generate", lambda *args: ConsistencyReport.model_validate(value))
    response = data["client"].post(data["path"], json=data["payload"], headers=data["headers"]["writer"])
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["issues"] == [] and result["references"] == []
    assert result["verdict"] == "insufficient"
    assert any("无法在本次资料中逐字核对" in note for note in result["limitations"])


def test_continuity_can_cite_another_selected_chapter(selection, monkeypatch):
    data = selection
    value = report(data).model_dump()
    value["issues"][0].update(category="continuity", basis={"kind": "chapter", "record_id": data["chapter_ids"][3],
        "field": "content", "quote": "第4章正文"})
    monkeypatch.setattr(agents, "generate", lambda *args: ConsistencyReport.model_validate(value))
    response = data["client"].post(data["path"], json=data["payload"], headers=data["headers"]["writer"])
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("suffix", ["", "/tasks"])
def test_foreign_accounts_and_mixed_projects_are_rejected_before_model(selection, monkeypatch, suffix):
    data = selection
    calls = []
    monkeypatch.setattr(agents, "generate", lambda *args: calls.append(args))
    assert data["client"].post(data["path"] + suffix, json=data["payload"]).status_code == 401
    assert data["client"].post(data["path"] + suffix, json=data["payload"], headers=data["headers"]["other"]).status_code == 404
    foreign = data["create"]("projects", title="另一本", genre="都市", setting="现代", tone="轻松", target_length="短篇", protagonist_goal="生活")
    foreign_chapter = data["create"]("chapters", project_id=foreign, chapter_number=1, title="另一本", content="其他小说正文")
    foreign_outline = data["create"]("outlines", project_id=foreign, summary="其他大纲", central_conflict="其他冲突")
    for payload in ({**data["payload"], "chapter_ids": [data["chapter_ids"][0], foreign_chapter]},
                    {**data["payload"], "outline_id": foreign_outline},
                    {**data["payload"], "chapter_ids": [999999]}):
        assert data["client"].post(data["path"] + suffix, json=payload, headers=data["headers"]["writer"]).status_code == 404
    assert calls == []


@pytest.mark.parametrize("ids", [[], [1, 1], list(range(1, 22))])
def test_empty_duplicate_and_excessive_selection_rejected(selection, ids):
    response = selection["client"].post(selection["path"], json={**selection["payload"], "chapter_ids": ids},
                                          headers=selection["headers"]["writer"])
    assert response.status_code == 422


@pytest.mark.parametrize("problem,status", [("empty", 409), ("large", 422), ("characters", 409), ("world", 409)])
def test_missing_material_and_large_input_do_not_call_model(selection, monkeypatch, problem, status):
    data = selection
    calls = []
    monkeypatch.setattr(agents, "generate", lambda *args: calls.append(args))
    with data["engine"].begin() as connection:
        if problem == "characters":
            connection.execute(text("DELETE FROM novel_character"))
        elif problem == "world":
            connection.execute(text("UPDATE novel_world SET is_current=0"))
        else:
            connection.execute(text("UPDATE novel_chapter SET content=:content WHERE id=:id"),
                               {"content": " " if problem == "empty" else "字" * 120001, "id": data["chapter_ids"][0]})
    response = data["client"].post(data["path"], json=data["payload"], headers=data["headers"]["writer"])
    assert response.status_code == status, response.text
    assert calls == []


@pytest.mark.parametrize("problem", ["chapter", "quote", "basis_id", "basis_quote", "basis_field", "verdict", "empty_drift"])
def test_invalid_citations_are_dropped_without_failing_the_report(selection, monkeypatch, problem):
    data = selection
    value = report(data).model_dump()
    issue = value["issues"][0]
    if problem == "chapter": issue["evidence"][0]["chapter_id"] = data["chapter_ids"][1]
    elif problem == "quote": issue["evidence"][0]["quote"] = "虚构原文"
    elif problem == "basis_id": issue["basis"]["record_id"] = 999999
    elif problem == "basis_quote": issue["basis"]["quote"] = "虚构人物能力"
    elif problem == "basis_field": issue["basis"]["field"] = "password"
    elif problem == "verdict": value["verdict"] = "consistent"
    else: value["issues"] = []
    monkeypatch.setattr(agents, "generate", lambda *args: ConsistencyReport.model_validate(value))
    response = data["client"].post(data["path"], json=data["payload"], headers=data["headers"]["writer"])
    assert response.status_code == 200, response.text
    result = response.json()
    if problem == "verdict":
        # 结论说“未发现偏移”，但给出了可核对的问题：按问题判定为发现偏移。
        assert result["verdict"] == "drifted" and len(result["issues"]) == 1
        assert any("结论与所列问题不一致" in note for note in result["limitations"])
    else:
        assert result["issues"] == []
        assert result["verdict"] == "insufficient"
        assert any("逐字核对" in note or "可核对的问题依据" in note for note in result["limitations"])


def test_mixed_valid_and_invalid_issues_keep_only_verified_ones(selection, monkeypatch):
    data = selection
    value = report(data).model_dump()
    second = deepcopy(value["issues"][0])
    second["title"] = "虚构问题"
    second["evidence"][0]["quote"] = "虚构原文"
    value["issues"].append(second)
    monkeypatch.setattr(agents, "generate", lambda *args: ConsistencyReport.model_validate(value))
    response = data["client"].post(data["path"], json=data["payload"], headers=data["headers"]["writer"])
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["verdict"] == "drifted" and len(result["issues"]) == 1
    assert result["issues"][0]["title"] == "凭空造水超出能力边界"
    assert any("另有 1 条问题" in note for note in result["limitations"])
    assert len(result["references"]) == 1


@pytest.mark.parametrize("verdict", ["consistent", "insufficient"])
def test_no_drift_and_insufficient_are_distinct_results(selection, monkeypatch, verdict):
    data = selection
    monkeypatch.setattr(agents, "generate", lambda *args: ConsistencyReport(
        verdict=verdict, summary="所选范围内未发现明确偏移" if verdict == "consistent" else "缺失中间章节，无法完整判断", issues=[]))
    response = data["client"].post(data["path"], json=data["payload"], headers=data["headers"]["writer"])
    assert response.status_code == 200 and response.json()["verdict"] == verdict


def test_scope_notes_and_model_limitations_are_all_preserved(selection, monkeypatch):
    data = selection
    with data["engine"].begin() as connection:
        connection.execute(text("UPDATE novel_chapter SET volume_id=NULL WHERE id=:id"), {"id": data["chapter_ids"][0]})
    limitations = [f"待核实资料{number}" for number in range(12)]
    monkeypatch.setattr(agents, "generate", lambda *args: ConsistencyReport(
        verdict="insufficient", summary="对应时期资料不足", issues=[], limitations=limitations))
    response = data["client"].post(data["path"], json=data["payload"], headers=data["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert len(response.json()["limitations"]) == 17
    assert set(limitations) <= set(response.json()["limitations"])


def test_background_review_is_explicit_streamed_deduplicated_and_account_scoped(selection, monkeypatch):
    data = selection
    entered, release = threading.Event(), threading.Event()
    calls = []

    def waiting(role, context, profile=None):
        if role is agents.ENTITY_DISCOVERY:
            return EntityDiscoveryReport()
        calls.append(1)
        emit_generation_event("thinking", text="核对能力与剧情方向")
        emit_generation_event("delta", text='{"summary":"发现能力偏移')
        entered.set()
        assert release.wait(15)
        return report(data)

    monkeypatch.setattr(agents, "generate", waiting)
    client, headers = data["client"], data["headers"]["writer"]
    before = snapshot(data)
    assert client.get("/api/v1/chapters", headers=headers).status_code == 200
    assert calls == []
    try:
        response = client.post(data["path"] + "/tasks", json=data["payload"], headers=headers)
        assert response.status_code == 202, response.text
        job_id = response.json()["id"]
        assert entered.wait(5)
        reverse = {**data["payload"], "chapter_ids": list(reversed(data["payload"]["chapter_ids"]))}
        assert client.post(data["path"] + "/tasks", json=reverse, headers=headers).json()["id"] == job_id
        detail = client.get(f"/api/v1/generation-jobs/{job_id}", headers=headers).json()
        assert detail["status"] == "running" and detail["thinking"] == "核对能力与剧情方向"
        assert "发现能力偏移" in detail["text"]
        assert client.get(f"/api/v1/generation-jobs/{job_id}/events", headers=data["headers"]["other"]).status_code == 404
        release.set()
        replay = client.get(f"/api/v1/generation-jobs/{job_id}/events", headers=headers)
        assert "event: result" in replay.text and "event: error" not in replay.text, replay.text
        assert calls == [1] and snapshot(data) == before
    finally:
        release.set()


def test_mcp_consistency_tool_is_read_only_and_returns_verified_report(selection):
    data = selection

    async def run():
        server = create_server("http://novel.test/api/v1", transport=httpx.ASGITransport(app=app),
                               auth_token=data["headers"]["writer"]["Authorization"].split()[1])
        async with create_connected_server_and_client_session(server) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            assert tools["check_novel_consistency"].annotations.readOnlyHint is True
            response = await client.call_tool("check_novel_consistency", {"project_id": data["project"], "payload": data["payload"]})
            assert not response.isError, response
            assert response.structuredContent["verdict"] == "drifted"
    asyncio.run(run())


def test_consistency_agent_streams_via_sdk_without_browsing_other_chapters(selection, monkeypatch):
    data, requests = selection, []
    settings = Settings(_env_file=None, API_KEY="test", PROXY_URL="https://model.test/v1", MODEL_NATIVE_TOOLS=True)
    monkeypatch.setattr(agents, "get_settings", lambda: settings)
    def respond(request):
        payload = json.loads(request.content)
        requests.append(payload)
        raw = (EntityDiscoveryReport().model_dump_json()
               if '正文实体审核员' in payload['messages'][-1]['content']
               else report(data).model_dump_json())
        frames = ''.join('data: ' + json.dumps({"choices": [{"delta": {"content": raw[index:index+20]}}]}) + '\n\n'
                         for index in range(0, len(raw), 20)) + 'data: [DONE]\n\n'
        return httpx.Response(200, content=frames.encode(), headers={"content-type": "text/event-stream"})

    monkeypatch.setattr(agents, "get_settings", lambda: settings)
    monkeypatch.setattr(agents, "OpenAI", lambda **kwargs: OpenAI(**kwargs, http_client=httpx.Client(transport=httpx.MockTransport(respond))))
    monkeypatch.setattr(agents, "generate", generate_agent)
    response = data["client"].post(data["path"], json=data["payload"], headers=data["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert response.json()["verdict"] == "drifted" and requests[0]["stream"] is True
    assert "tools" not in requests[0] and len(requests) == 2
    prompt = requests[0]["messages"][-1]["content"]
    context = json.loads(prompt.split("资料和用户要求：", 1)[1])
    assert context["outline"]["id"] == data["outline"]
    assert context["characters"][0]["abilities"] == "只能感知水脉，不能凭空造水"
    assert context["power_system"][0]["limitations"] == "不可无中生水"
    assert [row["chapter_number"] for row in context["selected_chapters"]] == [1, 4]
    assert "第2章正文" not in prompt and "第3章正文" not in prompt


def completed_report(data):
    client, headers = data["client"], data["headers"]["writer"]
    response = client.post(data["path"] + "/tasks", json=data["payload"], headers=headers)
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    events = client.get(f"/api/v1/generation-jobs/{job_id}/events", headers=headers)
    assert "event: result" in events.text and "event: error" not in events.text, events.text
    report = client.get(f"/api/v1/generation-jobs/{job_id}", headers=headers).json()["result"]
    assert report["job_id"] == job_id
    return f'{data["path"]}/{job_id}/issues/0', report


def repaired_body(number=1):
    return f"第{number}章。林川俯身感知已有河水的流向。" + "他沿着河岸寻找浅滩，小心引导舟船前进。" * 10


def repair_result(data, response):
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    headers, client = data["headers"]["writer"], data["client"]
    client.get(f"/api/v1/generation-jobs/{job_id}/events", headers=headers)
    return client.get(f"/api/v1/generation-jobs/{job_id}", headers=headers).json()


def test_task_report_is_available_in_approval_center(selection):
    data = selection
    _, report_data = completed_report(data)
    response = data["client"].get("/api/v1/approvals", headers=data["headers"]["writer"])
    assert response.status_code == 200, response.text
    issues = response.json()["consistency_issues"]
    assert any(item["job_id"] == report_data["job_id"] for item in issues)
    assert any(item["issue"]["title"] == report_data["issues"][0]["title"] for item in issues)


def test_bulk_adoption_repairs_selected_issues_in_one_job(selection, monkeypatch):
    data = selection
    value = report(data).model_dump()
    second = deepcopy(value["issues"][0])
    second["title"] = "第二处偏移"
    second["evidence"] = [{"chapter_id": data["chapter_ids"][3], "quote": "第4章正文，仅选中时可读取。"}]
    second["basis"] = {"kind": "character", "record_id": data["character"], "field": "abilities",
                       "quote": "不能凭空造水"}
    value["issues"].append(second)

    def generate(role, context, profile=None):
        if role is agents.CONSISTENCY_REPAIR:
            return ChapterContentDraft(content=repaired_body(1))
        return ConsistencyReport.model_validate(value)

    monkeypatch.setattr(agents, "generate", generate)
    _, report_data = completed_report(data)
    report_job = report_data["job_id"]
    client, headers = data["client"], data["headers"]["writer"]
    response = client.post(f'{data["path"]}/{report_job}/repairs/tasks',
                           json={"issue_indexes": [0, 1]}, headers=headers)
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    client.get(f"/api/v1/generation-jobs/{job_id}/events", headers=headers)
    detail = client.get(f"/api/v1/generation-jobs/{job_id}", headers=headers).json()
    assert detail["status"] == "completed", detail
    assert detail["result"]["completed_count"] == 2 and detail["result"]["failed_count"] == 0
    assert [row["status"] for row in detail["result"]["issues"]] == ["completed", "completed"]
    updated = client.get(f"/api/v1/generation-jobs/{report_job}", headers=headers).json()["result"]
    assert [issue["repair_status"] for issue in updated["issues"]] == ["completed", "completed"]
    with data["engine"].begin() as connection:
        contents = dict(connection.execute(text("SELECT id, content FROM novel_chapter WHERE id IN (:a, :b)"),
                                           {"a": data["chapter_ids"][0], "b": data["chapter_ids"][3]}).all())
    assert contents[data["chapter_ids"][0]].startswith("第1章。林川俯身感知已有河水的流向。")
    assert contents[data["chapter_ids"][3]].startswith("第1章。林川俯身感知已有河水的流向。")


def test_edit_suggestion_is_saved_without_writing_chapters_and_adoption_uses_edit(selection, monkeypatch):
    data = selection
    path, receipt = completed_report(data)
    before = snapshot(data)
    suggestion = "保留渡河情节，改为感知浅滩，借舟通过。" * 90  # Longer than generic rewrite instructions.
    headers, client = data["headers"]["writer"], data["client"]
    edited = client.patch(path, json={"suggestion": suggestion}, headers=headers)
    assert edited.status_code == 200, edited.text
    assert snapshot(data) == before
    saved = client.get(f'/api/v1/generation-jobs/{receipt["job_id"]}', headers=headers).json()["result"]
    assert saved["issues"][0]["suggestion"] == suggestion
    seen = []

    def generate(role, context, profile=None):
        assert role == agents.CONSISTENCY_REPAIR and role.tools == ()
        assert context["approved_fix"]["suggestion"] == suggestion
        assert context["chapter"]["id"] == data["chapter_ids"][0]
        assert [row["chapter_number"] for row in context["selected_chapters"]] == [1, 4]
        seen.append(context)
        return ChapterContentDraft(content=repaired_body())

    monkeypatch.setattr(agents, "generate", generate)
    result = repair_result(data, client.post(path + "/repair/tasks", json={"suggestion": suggestion}, headers=headers))
    assert result["status"] == "completed", result
    assert result["kind"] == "consistency_repair" and result["result"]["completed_count"] == 1
    assert len(seen) == 1
    for index, chapter_id in enumerate(data["chapter_ids"]):
        chapter = client.get(f"/api/v1/chapters/{chapter_id}", headers=headers).json()
        if index == 0:
            assert chapter["content"] == repaired_body() and chapter["status"] == "draft"
            assert chapter["word_count"] == sum(not c.isspace() for c in repaired_body())
        else:
            assert chapter["content"] == f"第{index + 1}章正文，仅选中时可读取。"
    after = snapshot(data)
    assert all(after[name] == rows for name, rows in before.items() if name != "novel_chapter")
    assert client.post(path + "/repair/tasks", json={"suggestion": suggestion}, headers=headers).status_code == 409
    assert client.patch(path, json={"suggestion": "再次编辑"}, headers=headers).status_code == 409
    saved = client.get(f'/api/v1/generation-jobs/{receipt["job_id"]}', headers=headers).json()["result"]
    assert saved["issues"][0]["repair_status"] == "completed"


@pytest.mark.parametrize("during_generation", [False, True])
def test_repair_rejects_changed_source_without_overwriting(selection, monkeypatch, during_generation):
    data = selection
    path, _ = completed_report(data)
    calls = []

    def edit_source():
        # A continuity reference matters even when it is not a repair target.
        with data["engine"].begin() as connection:
            connection.execute(text("UPDATE novel_chapter SET content='用户的新正文' WHERE id=:id"),
                               {"id": data["chapter_ids"][3]})

    def generate(role, context, profile=None):
        calls.append(1)
        edit_source()
        return ChapterContentDraft(content=repaired_body())

    monkeypatch.setattr(agents, "generate", generate)
    if not during_generation:
        edit_source()
    response = data["client"].post(path + "/repair/tasks", json={"suggestion": "改为借舟渡河"}, headers=data["headers"]["writer"])
    if during_generation:
        result = repair_result(data, response)
        assert result["status"] == "failed" and result["error"]["status"] == 409, result
    else:
        assert response.status_code == 409, response.text
        assert calls == []
    headers = data["headers"]["writer"]
    first = data["client"].get(f'/api/v1/chapters/{data["chapter_ids"][0]}', headers=headers).json()
    fourth = data["client"].get(f'/api/v1/chapters/{data["chapter_ids"][3]}', headers=headers).json()
    assert first["content"] == "林川凭空造出河流。" and fourth["content"] == "用户的新正文"


@pytest.mark.parametrize("fail_second", [False, True])
def test_multi_chapter_adoption_only_saves_after_every_generation_succeeds(selection, monkeypatch, fail_second):
    data = selection
    value = report(data).model_dump()
    value["issues"][0]["evidence"].append({"chapter_id": data["chapter_ids"][3], "quote": "第4章正文"})
    monkeypatch.setattr(agents, "generate", lambda *args: ConsistencyReport.model_validate(value))
    path, _ = completed_report(data)
    before = snapshot(data)
    calls = []

    def generate(role, context, profile=None):
        number = context["chapter"]["chapter_number"]
        calls.append(number)
        if fail_second and number == 4:
            raise ValueError("invalid model output")
        return ChapterContentDraft(content=repaired_body(number))

    monkeypatch.setattr(agents, "generate", generate)
    result = repair_result(data, data["client"].post(path + "/repair/tasks", json={"suggestion": "保持两章能力一致"}, headers=data["headers"]["writer"]))
    assert calls == [1, 4]
    if fail_second:
        assert result["status"] == "failed" and snapshot(data) == before
        assert data["client"].patch(path, json={"suggestion": "修改后可重试"}, headers=data["headers"]["writer"]).status_code == 200
    else:
        assert result["status"] == "completed", result
        assert {row["chapter_id"] for row in result["result"]["chapters"]} == {data["chapter_ids"][i] for i in (0, 3)}


def test_repair_and_suggestion_edits_require_ownership_and_valid_issue(selection, monkeypatch):
    data = selection
    path, _ = completed_report(data)
    calls = []
    monkeypatch.setattr(agents, "generate", lambda *args: calls.append(args))
    for method, suffix in (("patch", ""), ("post", "/repair/tasks")):
        request = getattr(data["client"], method)
        assert request(path + suffix, json={"suggestion": "修复"}).status_code == 401
        assert request(path + suffix, json={"suggestion": "修复"}, headers=data["headers"]["other"]).status_code == 404
        for suggestion in ("   ", "字" * 4001):
            assert request(path + suffix, json={"suggestion": suggestion}, headers=data["headers"]["writer"]).status_code == 422
        for index in (-1, 10):
            assert request(path[:-1] + str(index) + suffix, json={"suggestion": "修复"}, headers=data["headers"]["writer"]).status_code == 404
    assert calls == []


def test_running_repair_is_deduplicated_and_cannot_be_edited(selection, monkeypatch):
    data = selection
    path, _ = completed_report(data)
    entered, release = threading.Event(), threading.Event()

    def generate(role, context, profile=None):
        entered.set()
        assert release.wait(15)
        return ChapterContentDraft(content=repaired_body())

    monkeypatch.setattr(agents, "generate", generate)
    client, headers = data["client"], data["headers"]["writer"]
    try:
        response = client.post(path + "/repair/tasks", json={"suggestion": "改为借舟渡河"}, headers=headers)
        assert response.status_code == 202, response.text
        assert entered.wait(5)
        repeated = client.post(path + "/repair/tasks", json={"suggestion": "改为借舟渡河"}, headers=headers)
        assert repeated.status_code == 202 and repeated.json()["id"] == response.json()["id"]
        assert client.patch(path, json={"suggestion": "另一种修复"}, headers=headers).status_code == 409
        assert client.post(path + "/repair/tasks", json={"suggestion": "另一种修复"}, headers=headers).status_code == 409
        release.set()
        assert repair_result(data, response)["status"] == "completed"
    finally:
        release.set()


def two_issue_report(data, monkeypatch, same_chapter=False):
    value = report(data).model_dump()
    second = {**value["issues"][0], "title": "另一处能力偏移"}
    if not same_chapter:
        second["evidence"] = [{"chapter_id": data["chapter_ids"][3], "quote": "第4章正文"}]
    value["issues"].append(second)
    monkeypatch.setattr(agents, "generate", lambda *args: ConsistencyReport.model_validate(value))
    return completed_report(data)


def test_other_suggestions_can_be_adopted_after_a_saved_repair(selection, monkeypatch):
    data = selection
    path, _ = two_issue_report(data, monkeypatch)
    monkeypatch.setattr(agents, "generate", lambda role, context, profile=None: ChapterContentDraft(
        content=repaired_body(context["chapter"]["chapter_number"])))
    for index in (0, 1):
        response = data["client"].post(path[:-1] + str(index) + "/repair/tasks", json={"suggestion": "修复本章能力描述"}, headers=data["headers"]["writer"])
        result = repair_result(data, response)
        assert result["status"] == "completed", result
        assert result["result"]["chapters"][0]["chapter_number"] == (1 if index == 0 else 4)


def test_concurrent_repairs_never_overwrite_a_saved_repair(selection, monkeypatch):
    data = selection
    path, _ = two_issue_report(data, monkeypatch, same_chapter=True)
    entered = [threading.Event(), threading.Event()]
    release = [threading.Event(), threading.Event()]

    def generate(role, context, profile=None):
        index = int(context["approved_fix"]["title"] == "另一处能力偏移")
        entered[index].set()
        assert release[index].wait(15)
        return ChapterContentDraft(content=repaired_body(index + 1))

    monkeypatch.setattr(agents, "generate", generate)
    try:
        first = data["client"].post(path[:-1] + "0/repair/tasks", json={"suggestion": "修复能力描述"}, headers=data["headers"]["writer"])
        assert entered[0].wait(5)
        release[0].set()
        assert repair_result(data, first)["status"] == "completed"
        second = data["client"].post(path[:-1] + "1/repair/tasks", json={"suggestion": "修复能力描述"}, headers=data["headers"]["writer"])
        release[1].set()
        second_result = repair_result(data, second)
        assert second_result["status"] in {"completed", "failed"}
        if second_result["status"] == "failed":
            assert second_result["error"]["status"] == 409
        saved = data["client"].get(f'/api/v1/chapters/{data["chapter_ids"][0]}', headers=data["headers"]["writer"]).json()
        assert saved["content"].startswith("第1章。林川俯身感知已有河水的流向。")
    finally:
        for event in release:
            event.set()


def test_large_selection_uses_staged_chunks_and_parent_job(selection, monkeypatch):
    data = selection
    for number in range(5, 9):
        data["chapter_ids"].append(data["create"](
            "chapters", project_id=data["project"], volume_id=data["volume"], chapter_number=number,
            title=f"行舟{number}", summary="继续渡河", status="draft",
            content=f"第{number}章正文，林川继续感知水脉。"))
    data["payload"] = {"outline_id": data["outline"], "chapter_ids": data["chapter_ids"]}
    calls = []

    def staged(role, context, profile=None):
        calls.append(role)
        if role is agents.ENTITY_DISCOVERY:
            return EntityDiscoveryReport()
        if role is agents.CONSISTENCY_EVIDENCE:
            first = context["selected_chapters"][0]
            return ConsistencyChunkReport(
                chunk_id="chunk-1", chapter_ids=[row["id"] for row in context["selected_chapters"]],
                facts=[ConsistencyChunkFact(chapter_id=first["id"], chapter_number=first["chapter_number"],
                                            summary="林川在渡口继续行动", characters=["林川"],
                                            plot_events=["渡河"], foreshadows=[])],
                issues=[report(data).issues[0]], limitations=[f"分片限制{number}" for number in range(8)])
        if role is agents.CONSISTENCY_COMPARE:
            assert context["selected_chapters"] == [] and context["chunk_reports"]
            return report(data).model_copy(update={"limitations": [f"对照限制{number}" for number in range(12)]})
        if role in (agents.CONSISTENCY_MERGE, agents.CONSISTENCY_VERIFY):
            return report(data)
        raise AssertionError(f"unexpected role {role.title}")

    monkeypatch.setattr(agents, "generate", staged)
    response = data["client"].post(data["path"], json=data["payload"], headers=data["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert agents.CONSISTENCY_EVIDENCE in calls and agents.CONSISTENCY_COMPARE in calls
    assert calls.count(agents.CONSISTENCY_EVIDENCE) >= 2
    assert response.json()["verdict"] == "drifted"


def test_staged_chunk_failure_falls_back_to_single_chunk_check(selection, monkeypatch):
    data = selection
    for number in range(5, 9):
        data["chapter_ids"].append(data["create"](
            "chapters", project_id=data["project"], volume_id=data["volume"], chapter_number=number,
            title=f"行舟{number}", summary="继续渡河", status="draft",
            content=f"第{number}章正文，林川继续感知水脉。"))
    data["payload"] = {"outline_id": data["outline"], "chapter_ids": data["chapter_ids"]}
    calls = []

    def fallback(role, context, profile=None):
        calls.append(role)
        if role is agents.ENTITY_DISCOVERY:
            return EntityDiscoveryReport()
        if role is agents.CONSISTENCY_EVIDENCE:
            raise RuntimeError("分片结构化输出失败")
        if role is agents.CONSISTENCY:
            return report(data)
        if role is agents.CONSISTENCY_COMPARE:
            return report(data)
        if role in (agents.CONSISTENCY_MERGE, agents.CONSISTENCY_VERIFY):
            return report(data)
        raise AssertionError(f"unexpected role {role.title}")

    monkeypatch.setattr(agents, "generate", fallback)
    response = data["client"].post(data["path"], json=data["payload"], headers=data["headers"]["writer"])
    assert response.status_code == 200, response.text
    assert calls.count(agents.CONSISTENCY) >= 2
    assert response.json()["verdict"] == "drifted"


def test_parent_task_exposes_child_subagents(selection, monkeypatch):
    data = selection
    for number in range(5, 9):
        data["chapter_ids"].append(data["create"](
            "chapters", project_id=data["project"], volume_id=data["volume"], chapter_number=number,
            title=f"行舟{number}", summary="继续渡河", status="draft",
            content=f"第{number}章正文，林川继续感知水脉。"))
    data["payload"] = {"outline_id": data["outline"], "chapter_ids": data["chapter_ids"]}

    def staged(role, context, profile=None):
        if role is agents.ENTITY_DISCOVERY:
            return EntityDiscoveryReport()
        if role is agents.CONSISTENCY_EVIDENCE:
            first = context["selected_chapters"][0]
            return ConsistencyChunkReport(
                chunk_id="chunk", chapter_ids=[row["id"] for row in context["selected_chapters"]],
                facts=[ConsistencyChunkFact(chapter_id=first["id"], chapter_number=first["chapter_number"],
                                            summary="林川继续行动", characters=["林川"],
                                            plot_events=["渡河"], foreshadows=[])],
                issues=[], limitations=[])
        if role is agents.CONSISTENCY_COMPARE:
            return report(data)
        if role in (agents.CONSISTENCY_MERGE, agents.CONSISTENCY_VERIFY):
            return report(data)
        raise AssertionError(f"unexpected role {role.title}")

    monkeypatch.setattr(agents, "generate", staged)
    response = data["client"].post(data["path"] + "/tasks", json=data["payload"],
                                   headers=data["headers"]["writer"])
    assert response.status_code == 202, response.text
    parent_id = response.json()["id"]
    for _ in range(200):
        detail = data["client"].get(f"/api/v1/generation-jobs/{parent_id}",
                                    headers=data["headers"]["writer"]).json()
        if detail["status"] != "running":
            break
        import time
        time.sleep(0.02)
    assert detail["status"] == "completed", detail
    children = data["client"].get(f"/api/v1/generation-jobs/{parent_id}/children",
                                  headers=data["headers"]["writer"]).json()["items"]
    assert len(children) >= 2
    assert all(item["kind"] == "consistency_stage" for item in children)
    assert any("分片取证" in item["title"] for item in children)



def test_individual_adoption_after_batch_repair_uses_updated_snapshot(selection, monkeypatch):
    data = selection
    path, _ = two_issue_report(data, monkeypatch)
    monkeypatch.setattr(agents, "generate", lambda role, context, profile=None: ChapterContentDraft(
        content=repaired_body(context["chapter"]["chapter_number"])))
    report_path = path.split("/issues/", 1)[0]
    batch = data["client"].post(report_path + "/repairs/tasks", json={"issue_indexes": [0]}, headers=data["headers"]["writer"])
    assert batch.status_code == 202, batch.text
    assert "completed" in [row["status"] for row in repair_result(data, batch)["result"]["issues"]]
    single = data["client"].post(path[:-1] + "1/repair/tasks", json={"suggestion": "修复另一章"},
                                 headers=data["headers"]["writer"])
    assert single.status_code == 202, single.text
    result = repair_result(data, single)
    assert result["status"] == "completed", result
    assert result["result"]["chapters"][0]["chapter_number"] == 4



def test_repair_accepts_whitespace_normalized_quotes(selection, monkeypatch):
    data = selection
    value = report(data).model_dump()
    value["issues"][0]["evidence"][0]["quote"] = "林川 凭空\n造出河流。"
    monkeypatch.setattr(agents, "generate", lambda *args: ConsistencyReport.model_validate(value))
    path, _ = completed_report(data)
    monkeypatch.setattr(agents, "generate", lambda *args: ChapterContentDraft(content=repaired_body()))
    response = data["client"].post(path + "/repair/tasks", json={"suggestion": "修复能力描述"},
                                   headers=data["headers"]["writer"])
    assert response.status_code == 202, response.text
    result = repair_result(data, response)
    assert result["status"] == "completed", result
    assert result["result"]["completed_count"] == 1


def test_chapter_contract_and_conformance_task(selection, monkeypatch):
    data = selection
    chapter_id = data["chapter_ids"][0]
    contract = data["client"].get(f"/api/v1/writing/chapters/{chapter_id}/contract",
                                   headers=data["headers"]["writer"])
    assert contract.status_code == 200, contract.text
    assert contract.json()["chapter_number"] == 1
    assert contract.json()["goal"]

    def fake(role, context, profile=None):
        assert role is agents.CHAPTER_CONFORMANCE
        assert context["contract"]["chapter_id"] == chapter_id
        assert context["chapter"]["content"]
        return ChapterConformanceReport(verdict="partial", summary="本章缺一个契约要求的动作",
            issues=[ChapterConformanceIssue(severity="major", category="missing_event",
                title="缺少渡河动作", evidence="林川凭空造出河流。", suggestion="补写林川感知并引导河水。")],
            limitations=[])

    monkeypatch.setattr(agents, "generate", fake)
    response = data["client"].post(f"/api/v1/writing/chapters/{chapter_id}/conformance/tasks",
                                    json={"instruction": "重点看渡河"}, headers=data["headers"]["writer"])
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    for _ in range(200):
        detail = data["client"].get(f"/api/v1/generation-jobs/{job_id}",
                                     headers=data["headers"]["writer"]).json()
        if detail["status"] != "running":
            break
        import time
        time.sleep(0.02)
    assert detail["kind"] == "chapter_conformance"
    assert detail["result"]["verdict"] == "partial"
    assert detail["result"]["issues"][0]["category"] == "missing_event"
    assert load_chapter_check_state(data["engine"], chapter_id)["conformance"]["report"]["verdict"] == "partial"



def test_failed_repair_returns_issue_to_approval_pending(selection, monkeypatch):
    data = selection
    path, _ = completed_report(data)
    approvals = data["client"].get("/api/v1/approvals", headers=data["headers"]["writer"]).json()
    item = next(row for row in approvals["consistency_issues"] if row["issue_index"] == 0)
    marked = data["client"].post(f'/api/v1/approvals/consistency/{item["id"]}/status',
                                 json={"status": "approved"}, headers=data["headers"]["writer"])
    assert marked.status_code == 200, marked.text

    def broken(*args, **kwargs):
        raise RuntimeError("模拟修复失败")

    monkeypatch.setattr(agents, "generate", broken)
    response = data["client"].post(path + "/repair/tasks", json={"suggestion": "修复能力描述"},
                                   headers=data["headers"]["writer"])
    assert response.status_code == 202, response.text
    result = repair_result(data, response)
    assert result["status"] == "failed"
    pending = data["client"].get("/api/v1/approvals", headers=data["headers"]["writer"]).json()
    assert any(row["job_id"] == item["job_id"] and row["issue_index"] == 0
               for row in pending["consistency_issues"])


def test_book_consistency_covers_all_outlines_and_marks_stale(selection, monkeypatch):
    data = selection
    create = data["create"]
    other_outline = create("outlines", project_id=data["project"], version_no=2,
                           summary="全书书级核对第二卷", central_conflict="另一卷冲突")
    other_volume = create("outline-volumes", outline_id=other_outline, volume_number=2,
                          title="第二卷终点", summary="第二卷摘要")
    fifth = create("chapters", project_id=data["project"], volume_id=other_volume, chapter_number=5,
                   title="终点章", summary="终点章摘要", content="第5章正文，用于验证跨大纲覆盖。")
    with data["engine"].begin() as connection:
        contents = {int(row["chapter_number"]): row["content"] for row in connection.execute(text(
            "SELECT chapter_number, content FROM novel_chapter WHERE project_id=:project AND chapter_number IN (1, 2, 5)"),
            {"project": data["project"]}).mappings().all()}
        connection.execute(character_progress.insert(), [
            {"project_id": data["project"], "chapter_id": data["chapter_ids"][number - 1] if number < 5 else fifth,
             "character_id": data["character"], "content_hash": body_hash(contents[number]),
             "actions": "林川在渡口", "current_state": "林川在渡口", "relationships": "",
             "evidence": json.dumps([contents[number]], ensure_ascii=False)}
            for number in (1, 2, 5)
        ])
    blocked = data["client"].patch(
        f'/api/v1/projects/{data["project"]}', json={"status": "completed"},
        headers=data["headers"]["writer"])
    assert blocked.status_code == 409 and "尚无全书一致性基线" in blocked.json()["detail"]
    direct = data["client"].post(
        "/api/v1/projects", json={"title": "不能直接完本", "status": "completed"},
        headers=data["headers"]["writer"])
    assert direct.status_code == 422
    seen = {}

    def generate(role, context, profile=None):
        assert role == agents.CONSISTENCY
        seen["numbers"] = [row["chapter_number"] for row in context["selected_chapters"]]
        seen["outline_id"] = context["outline"]["id"]
        seen["volume_count"] = len(context["volumes"])
        return ConsistencyReport(verdict="consistent", summary="未发现偏移", limitations=[], issues=[])

    monkeypatch.setattr(agents, "generate", generate)
    generation_jobs.store.engine_factory = lambda: data["engine"]
    account_id = data["client"].get("/api/v1/auth/me", headers=data["headers"]["writer"]).json()["id"]
    token = data["headers"]["writer"]["Authorization"].split()[1]

    async def run():
        token_context = AUTH_TOKEN.set(token)
        try:
            summary = await consistency_api.start_book_consistency(
                data["project"], WritingInput(), SimpleNamespace(id=account_id), data["engine"])
            job = generation_jobs.store.jobs[summary["id"]]
            result = await generation_jobs.store.wait(job)
            await generation_jobs.store.flush()
            return job, result
        finally:
            AUTH_TOKEN.reset(token_context)

    job, result = asyncio.run(run())
    assert seen["numbers"] == [1, 2, 3, 4, 5]
    assert seen["outline_id"] == other_outline and seen["volume_count"] == 2
    assert job.request["book_scope"] is True
    assert result["auto_scope"] == "book"
    assert [row["chapter_number"] for row in result["chapters"]] == [1, 2, 3, 4, 5]
    assert {str(data["chapter_ids"][0]), str(data["chapter_ids"][1]), str(fifth)} <= set(result["chapter_entities"])
    matrix = data["client"].get(
        f'/api/v1/writing/projects/{data["project"]}/consistency/coverage',
        headers=data["headers"]["writer"])
    assert matrix.status_code == 200, matrix.text
    assert matrix.json()["coverage"]["current"] == 5
    assert len(matrix.json()["volumes"]) == 2
    assert set(result["audited_chapter_ids"]) == set(data["chapter_ids"]) | {
        row["id"] for row in data["client"].get(
            "/api/v1/chapters", params={"project_id": data["project"], "limit": 100},
            headers=data["headers"]["writer"]).json()["items"] if row["chapter_number"] == 5}

    state = consistency_api.book_consistency_state(data["engine"], data["project"])
    assert state["available"] and state["coverage"]["current"] == 5
    assert state["coverage"]["stale"] == 0 and state["coverage"]["never"] == 0
    endpoint = data["client"].get(
        f'/api/v1/writing/projects/{data["project"]}/consistency/book',
        headers=data["headers"]["writer"])
    assert endpoint.status_code == 200, endpoint.text
    assert endpoint.json()["baseline"]["job_id"] == job.id
    assert endpoint.json()["completion"]["ready"] is True
    canon_ids = []
    for value in ("甲", "乙"):
        created_assertion = data["client"].post(
            f'/api/v1/writing/projects/{data["project"]}/canon/assertions',
            json={"entity_type": "item", "entity_key": "渡舟令", "attribute": "owner",
                  "value": value, "valid_from_chapter": 1}, headers=data["headers"]["writer"])
        assert created_assertion.status_code == 201, created_assertion.text
        canon_ids.append(created_assertion.json()["id"])
    canon_block = data["client"].patch(
        f'/api/v1/projects/{data["project"]}', json={"status": "completed"},
        headers=data["headers"]["writer"])
    assert canon_block.status_code == 409 and "正典确定性规则" in canon_block.json()["detail"]
    for assertion_id in canon_ids:
        rejected = data["client"].post(
            f"/api/v1/writing/canon/assertions/{assertion_id}/status",
            json={"status": "superseded"}, headers=data["headers"]["writer"])
        assert rejected.status_code == 200, rejected.text
    completed = data["client"].patch(
        f'/api/v1/projects/{data["project"]}', json={"status": "completed"},
        headers=data["headers"]["writer"])
    assert completed.status_code == 200, completed.text
    reopened = data["client"].patch(
        f'/api/v1/projects/{data["project"]}', json={"status": "writing"},
        headers=data["headers"]["writer"])
    assert reopened.status_code == 200, reopened.text

    with data["engine"].begin() as connection:
        connection.execute(text("UPDATE novel_chapter SET content=:content WHERE id=:id"),
                           {"content": "第1章被改写后，书级基线应把它标记为待复核。",
                            "id": data["chapter_ids"][0]})
    state = consistency_api.book_consistency_state(data["engine"], data["project"])
    assert state["coverage"]["current"] == 2
    assert state["coverage"]["stale"] == 3 and state["coverage"]["stale_chapter_numbers"] == [1, 2, 5]
    assert state["coverage"]["dependency_stale_chapter_numbers"] == [2, 5]
    stale_gate = data["client"].patch(
        f'/api/v1/projects/{data["project"]}', json={"status": "completed"},
        headers=data["headers"]["writer"])
    assert stale_gate.status_code == 409 and "第 1" in stale_gate.json()["detail"]
    health = asyncio.run(writing.compute_health(data["engine"], data["project"]))
    assert health["consistency"]["scope"] == "book"
    assert health["consistency"]["coverage"]["stale"] == 3
    assert any(row.get("title") == "全书一致性核对已过期" for row in health["findings"])
