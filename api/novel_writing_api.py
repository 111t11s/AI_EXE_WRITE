"""Coordinate writing agents with scoped MCP context and validated saves."""

import json
import re
from collections import Counter
from uuid import uuid4

import httpx
from api.ai_tells import scan, summary_line
from api.writing_schemas import HealthFindingRef, HealthFixRequest
from api.ai_tells import level_for as level_for_tells
from api.batch_jobs import run_child
from agents.humanizer_skills import humanizer_prompt
from math import ceil
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Response
from openai import APIConnectionError, APIStatusError, APITimeoutError
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from agents import writing_agents as agents
from agents.llm_streaming import THINKING_MODE, IncompleteGenerationError, emit_generation_event
from agents.outline_skills import OutlineSkillError
from agents.prose_skills import ProseSkillError
from api.generation_stream import generation_response
from api import generation_jobs
from api.canon_ledger import canon_health, chapter_plan_precheck
from db import generation_jobs as job_db
from db import consistency_issues as consistency_issue_db
from api.account_api import CurrentAccount
from api.ownership import require_resource
from agents.mcp.worldbuilding import NovelToolError, call_novel_tool, novel_session
from api.novel_crud_api import Database, get_row, response_row
from api.novel_schemas import RowId, Sequence
from api.novel_writing_store import (character_name_key, clean_chapter_summary, next_volume_number,
                                     outline_volume_number, require_empty_plan, save_chapter_conflicts, save_chapter_plan, save_chapter_summary, save_draft,
                                     save_outline, save_planned_chapter, save_style_baseline, set_planned_range,
                                     save_world_draft)
from api.novel_writing_store import (save_characters, save_rewritten_draft, save_character_progress,
                                     save_continued_draft, load_chapter_check_state,
                                     merge_chapter_check_state, load_chapter_plan, merge_chapter_plan,
                                     supplement_plan_cast_characters, chapter_plan_usage_for_project,
                                     chapter_plan_uniqueness_problem)
from api.novel_tables import tables
from api.outline_plan import (attach_cast_to_volume, brief_plot_progression, brief_violation_hint,
                              expand_cast_slots, load_plan_brief, update_plan_brief,
                              validate_outline_brief)
from api.database import transaction
from sqlalchemy import func, select, update
from db.connection import legacy_json_columns
from db import foreshadows as foreshadow_db
from db import chapter_characters as chapter_cast_db
from db import character_aliases as alias_db
from db import character_templates as character_template_db
from db import facts as facts_db
from db import health_reports
from db import misc_notes as misc_db
from agents.writing_agents import compact_style_baseline
from api.volume_budget import VolumeBudgetError, volume_budget as split_volume_budget
from api.writing_schemas import (
    ChapterPlanReceipt, ChapterPlanRequest, DraftReceipt, DraftRequest, OutlineDraft, OutlineReceipt, OutlineRequest,
    OutlineSuggestRequest,
    FORESHADOW_CATEGORY_LABELS,
    ReviewReport, ReviewReceipt, ChapterConformanceReport, WritingInput,
    CoreCharacterRequest, SupportingCharacterRequest, CharacterReceipt, WorldGenerateRequest,
    CharacterProgressReceipt,
    BatchDraftRequest, BatchDraftReceipt, BatchDraftChapterReceipt,
    CharacterFactionDraft, CharacterRelationshipDraft,
    HumanizeRequest, BatchHumanizeRequest,
)
from api.chapter_health import chapter_checks, visible_length
from api.novel_health import build_health_report
from api.character_profiles import validate_profiles
from api.chapter_contract import build_chapter_contract
from core.app_logging import get_logger
from core.models import ModelProfileError, endpoint_host, resolve_profile, safe_error_reason


router = APIRouter(prefix="/writing", tags=["小说写作智能体"])
logger = get_logger("novel_writing")
READER_GATE_MAX_RETRIES = 2


async def read(session, table, record_id):
    return await call_novel_tool(session, f"read_novel_{table}", {"record_id": record_id})


async def listing(session, table, **filters):
    page = await call_novel_tool(session, f"list_novel_{table}", {"filters": filters})
    return page["items"]


def excerpt(row, *fields, limit=1400):
    return {key: value[:limit] if isinstance(value, str) else value for key in fields if (value := row.get(key)) is not None}


async def project_context(session, project_id, include_characters=True):
    project = await read(session, "project", project_id)
    worlds = await listing(session, "world", project_id=project_id, is_current=True, limit=2)
    if len(worlds) != 1:
        raise HTTPException(409, "请先为小说项目设置唯一的当前世界观")
    characters = await all_context_rows(session, "character", project_id=project_id) if include_characters else []
    return {
        "project": excerpt(project, "id", "title", "genre", "setting", "tone", "target_length", "premise", "protagonist_goal", "protagonist_mode"),
        "style_baseline": compact_style_baseline(project.get("style_baseline")),
        "world": excerpt(worlds[0], "id", "title", "summary", "era", "history", "rules", "cultures", limit=2400),
        "characters": [excerpt(item, "id", "name", "role", "summary", "personality", "background", "goal", "motivation",
                               "weakness", "abilities", "character_arc", "status", "gender", "age",
                               "appearance", "speech_style", "arc_stage", limit=600) for item in characters],
    }


async def all_context_rows(session, table, **filters):
    rows = []
    while True:
        page = await call_novel_tool(session, f"list_novel_{table}",
                                     {"filters": {**filters, "limit": 100, "offset": len(rows)}})
        rows.extend(page["items"])
        if not page["has_more"]:
            return rows
        if not page["items"] or len(rows) >= 500:
            raise HTTPException(422, "小说资料记录过多，请缩减单个项目资料后重试")


async def character_context(session, project_id, outline_id=None, max_chars=150000):
    context = await project_context(session, project_id, include_characters=False)
    world = await read(session, "world", context["world"]["id"])
    project = await read(session, "project", project_id)
    # Owner labels are presentation data, not part of the novel snapshot checked on save.
    context["project"] = {key: value for key, value in project.items() if key in tables["novel_project"].c}
    context["world"] = world
    sources = [("novel_world", world)]
    context["characters"] = await all_context_rows(session, "character", project_id=project_id)
    sources.append(("novel_project", context["project"]))
    sources.extend(("novel_character", row) for row in context["characters"])
    for name in ("region", "power_system", "cheat_system", "faction"):
        rows = await all_context_rows(session, name, world_id=world["id"])
        context[name] = rows
        sources.extend((f"novel_{name}", row) for row in rows)
    for system in context["power_system"]:
        ranks = await all_context_rows(session, "power_rank", power_system_id=system["id"])
        context.setdefault("power_ranks", []).extend(ranks)
        sources.extend(("novel_power_rank", row) for row in ranks)
    if outline_id is not None:
        outline = await read(session, "outline", outline_id)
        if outline["project_id"] != project_id:
            raise HTTPException(404, "相关小说记录不存在")
        context["outline"] = outline
        sources.append(("novel_outline", outline))
        volumes = await all_context_rows(session, "outline_volume", outline_id=outline_id)
        context["volumes"] = []
        for volume in volumes:
            raw_beats = await all_context_rows(session, "plot_beat", volume_id=volume["id"])
            ordered = sorted(raw_beats, key=lambda row: (row.get("sort_order") or 0, row["id"]))
            beats = [{**row, "node_number": index,
                      "node_label": f"第{volume['volume_number']}卷第{index}节点"}
                     for index, row in enumerate(ordered, 1)]
            cast = await all_context_rows(session, "volume_character", volume_id=volume["id"])
            context["volumes"].append({**volume, "beats": beats, "cast": cast})
            sources.append(("novel_outline_volume", volume))
            sources.extend(("novel_plot_beat", row) for row in raw_beats)
            sources.extend(("novel_volume_character", row) for row in cast)
    # Keep a useful bound rather than silently omitting later characters or plot nodes.
    if max_chars is not None and len(json.dumps(context, ensure_ascii=False, default=str)) > max_chars:
        raise HTTPException(422, "角色生成资料超过单次容量，请精简世界观、角色或大纲")
    return context, sources


async def character_profile_context(session, project_id, outline_id, volume_id=None):
    context, sources = await character_context(session, project_id, outline_id)
    volumes = [row for row in context["volumes"] if volume_id is None or row["id"] == volume_id]
    if not volumes:
        raise HTTPException(404, "目标分卷不属于当前大纲")
    context["writing_progress"] = []
    for volume in volumes:
        chapters = await all_context_rows(session, "chapter", project_id=project_id, volume_id=volume["id"])
        sources.extend(("novel_chapter", row) for row in chapters)
        written = [row for row in chapters if row["content"].strip()]
        context["writing_progress"].append({
            "volume_id": volume["id"], "planned_chapters": len(chapters), "written_chapters": len(written),
            "last_written_chapter": max((row["chapter_number"] for row in written), default=None),
            "chapters": [{key: row[key] for key in ("id", "chapter_number", "title", "summary", "status")} for row in chapters],
            "note": "这里只提供写作数量与章节计划，不包含正文；不能据此确认某个角色行动或结局已发生。",
        })
    if len(json.dumps(context, ensure_ascii=False, default=str)) > 200000:
        raise HTTPException(422, "角色档案与进度资料超过单次容量，请减少章节或精简资料")
    return context, sources


def reusable_characters(context, volume_id):
    target = next((row for row in context["volumes"] if row["id"] == volume_id), None)
    if target is None:
        raise HTTPException(404, "目标分卷不属于当前大纲")
    previous = sorted((row for row in context["volumes"] if row["volume_number"] < target["volume_number"]),
                      key=lambda row: row["volume_number"])
    candidates = []
    for character in context["characters"]:
        if character["role"].startswith("主角"):
            continue
        history = []
        has_cast = any(row["character_id"] == character["id"] for volume in context["volumes"] for row in volume["cast"])
        for volume in previous:
            assignment = next((row for row in volume["cast"] if row["character_id"] == character["id"]), None)
            # Earlier releases included a volume's title in summaries, without cast links.
            if assignment or (not has_cast and volume["title"] in character["summary"]):
                history.append({"volume_id": volume["id"], "volume_number": volume["volume_number"],
                                "title": volume["title"], "scenes": assignment["scenes"] if assignment else character["summary"]})
        if history:
            candidates.append({**character, "previous_scenes": history})
    return target, candidates


@router.get("/volumes/{volume_id}/reusable-characters", summary="查询前面分卷可复用的配角及戏份")
async def list_reusable_characters(volume_id: RowId, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_outline_volume", volume_id, user.id)
    with transaction(engine) as connection:
        relation = tables["novel_outline_volume"]
        outline_id = connection.scalar(select(relation.c.outline_id).where(relation.c.id == volume_id))
    project_id = await run_in_threadpool(task_project, engine, "novel_outline", outline_id, user.id)
    context, _ = await load_context(character_context, project_id, outline_id)
    _, candidates = reusable_characters(context, volume_id)
    return {"items": candidates}


def ensure_character_assignments(artifact, context, *, core):
    """Fill any missing faction or protagonist link before the atomic save."""
    existing_characters = list(context.get("characters", []))
    generated_characters = artifact.characters
    all_names = {character_name_key(row["name"]) for row in existing_characters}
    all_names.update(character_name_key(row.name) for row in generated_characters)
    faction_names = {character_name_key(row["name"]): row["name"] for row in context.get("faction", [])}
    for faction in artifact.new_factions:
        faction_names.setdefault(character_name_key(faction.name), faction.name)

    leads = [row for row in existing_characters if row.get("role", "").startswith("主角")]
    leads.extend(row for row in generated_characters if row.category == "protagonist")
    if not core and not leads:
        raise HTTPException(409, "请先生成男主和女主，再创建配角关系")

    def add_faction(name, summary):
        key = character_name_key(name)
        faction_names[key] = name
        artifact.new_factions.append(CharacterFactionDraft(
            name=name, faction_type="自动归属", summary=summary[:4000]))

    for character in generated_characters:
        faction_key = character_name_key(character.faction_name)
        if faction_key and faction_key not in faction_names:
            # Keep the model's chosen name and create a concrete faction record
            # when it did not include a separate faction definition.
            add_faction(character.faction_name,
                        f"{character.name}及相关人物所属的势力。设定依据：{character.summary}")
        elif not faction_key:
            if not faction_names:
                add_faction("独立行动者", "用于归档尚未加入固定组织的独立角色，可在势力树中调整为具体势力。")
            character.faction_name = next(iter(faction_names.values()))
        else:
            character.faction_name = faction_names[faction_key]

        valid_relationships = []
        for relationship in character.relationships:
            target_key = character_name_key(relationship.target_name)
            if target_key in all_names and target_key != character_name_key(character.name):
                valid_relationships.append(relationship)
        character.relationships = valid_relationships
        protagonist_targets = [row for row in leads
                               if character_name_key(row["name"] if isinstance(row, dict) else row.name)
                               != character_name_key(character.name)]
        has_lead_link = any(character_name_key(item.target_name) in {
            character_name_key(row["name"] if isinstance(row, dict) else row.name) for row in protagonist_targets
        } for item in character.relationships)
        if not has_lead_link and protagonist_targets:
            target = protagonist_targets[0]
            target_name = target["name"] if isinstance(target, dict) else target.name
            character.relationships.append(CharacterRelationshipDraft(
                target_name=target_name,
                relationship_type="主线关联" if character.category != "protagonist" else "共同主角",
                description=(f"{character.name}与{target_name}共同承载当前大纲主线；具体关系随剧情展开。"
                             if character.category == "protagonist" else
                             f"{character.name}参与{target_name}所在的主线剧情，具体关系可随剧情发展调整。")))


MAX_AUTO_SUPPORTING = 8
PROTAGONIST_MODE_RULES = {
    "dual": {"count": 2, "gender": Counter({"男": 1, "女": 1})},
    "single_male": {"count": 1, "gender": Counter({"男": 1})},
    "single_female": {"count": 1, "gender": Counter({"女": 1})},
    "ensemble": {"count": (3, 5), "gender": None},
}


def project_protagonist_mode(engine, project_id):
    project = tables["novel_project"]
    with engine.connect() as connection:
        return connection.scalar(select(project.c.protagonist_mode).where(
            project.c.id == project_id)) or "dual"


def save_protagonist_mode(engine, project_id, mode):
    project = tables["novel_project"]
    with transaction(engine) as connection:
        connection.execute(update(project).where(project.c.id == project_id).values(protagonist_mode=mode))


def validate_character_counts(artifact, *, core: bool, mode: str = "dual", count=None) -> None:
    """角色批次的层级/数量/性别校验；不通过就整批不保存。"""
    counts = Counter(item.category for item in artifact.characters)
    if core:
        expected = PROTAGONIST_MODE_RULES.get(mode, PROTAGONIST_MODE_RULES["dual"])
        if any(value for key, value in counts.items() if key != "protagonist"):
            raise HTTPException(502, "核心角色批次只能返回 protagonist 层级，本批次未保存")
        leads = counts["protagonist"]
        allowed = expected["count"] if isinstance(expected["count"], tuple) else (expected["count"], expected["count"])
        if not allowed[0] <= leads <= allowed[1]:
            raise HTTPException(502, f"当前主角配置「{mode}」应生成 {allowed[0]}—{allowed[1]} 位主角，"
                                     f"模型返回 {leads} 位，本批次未保存")
        if expected["gender"] is not None and Counter(item.gender for item in artifact.characters) != expected["gender"]:
            raise HTTPException(502, f"当前主角配置「{mode}」的性别要求未满足，本批次未保存")
        return
    if count is not None:
        if counts["supporting"] != count or any(value for key, value in counts.items() if key != "supporting"):
            raise HTTPException(502, "模型返回的角色数量或层级与请求不符，本批次未保存")
        return
    if any(item.category != "supporting" for item in artifact.characters):
        raise HTTPException(502, "自动挑选配角时只能返回 supporting 层级的角色，本批次未保存")
    if len(artifact.characters) > MAX_AUTO_SUPPORTING:
        raise HTTPException(502, f"一次最多生成 {MAX_AUTO_SUPPORTING} 位配角，模型返回 "
                                 f"{len(artifact.characters)} 位，本批次未保存；可指定数量后重试")


async def create_characters(project_id, outline_id, payload, user, engine):
    core = isinstance(payload, CoreCharacterRequest)
    if core:
        outline_id = payload.outline_id
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    # Core characters are part of the active story plan whenever an outline
    # already exists.  Keep the field optional only for a brand-new project
    # that has not received its first outline yet.
    if core and outline_id is None:
        outline_id = await run_in_threadpool(latest_outline_id, engine, project_id)
    if outline_id is not None:
        await run_in_threadpool(require_resource, engine, "novel_outline", outline_id, user.id)
    emit_generation_event("status", message="正在通过 MCP 读取世界观、已有角色和剧情资料…")
    if outline_id is not None:
        context, sources = await load_context(character_profile_context, project_id, outline_id, payload.volume_id)
        if core and not context["volumes"]:
            raise HTTPException(409, "当前大纲尚未生成分卷，无法按大纲绑定核心人物")
    else:
        context, sources = await load_context(character_context, project_id)
    if core and any(row["role"].startswith("主角") for row in context["characters"]):
        raise HTTPException(409, "男女主已生成；后续只能根据大纲添加配角")
    volume_id = payload.volume_id
    selected = [] if core else payload.reuse_character_ids
    legacy_assignments = []
    if volume_id is not None:
        target, candidates = reusable_characters(context, volume_id)
        by_id = {row["id"]: row for row in candidates}
        if any(record_id not in by_id for record_id in selected):
            raise HTTPException(422, "只能复用同一大纲前面分卷已经出场的配角")
        context["target_volume"] = target
        context["reuse_characters"] = [by_id[record_id] for record_id in selected]
        for character in context["reuse_characters"]:
            for scene in character["previous_scenes"]:
                previous_volume = next(row for row in context["volumes"] if row["id"] == scene["volume_id"])
                if not any(row["character_id"] == character["id"] for row in previous_volume["cast"]):
                    legacy_assignments.append((scene["volume_id"], character["id"], scene["scenes"]))
    context["character_templates"] = await run_in_threadpool(
        character_template_db.list_templates, engine, user.id, "", 12)
    if context["character_templates"]:
        await run_in_threadpool(character_template_db.mark_injected, engine, user.id,
                                [item["id"] for item in context["character_templates"]])
    artifact = await generate(agents.CORE_CHARACTERS if core else agents.SUPPORTING_CHARACTERS, context, payload)
    if core:
        mode = payload.protagonist_mode or await run_in_threadpool(project_protagonist_mode, engine, project_id)
        validate_character_counts(artifact, core=True, mode=mode)
        if payload.protagonist_mode:
            await run_in_threadpool(save_protagonist_mode, engine, project_id, payload.protagonist_mode)
    else:
        validate_character_counts(artifact, core=False, count=payload.supporting_count)
        if payload.requirements:
            slots = expand_cast_slots(payload.requirements)
            if len(artifact.characters) != len(slots):
                raise HTTPException(502, f"按需求单应生成 {len(slots)} 位角色，"
                                         f"模型返回 {len(artifact.characters)} 位，本批次未保存")
            if artifact.new_factions:
                raise HTTPException(502, "按需求单生成角色时不能新建势力，本批次未保存")
            allowed = {character_name_key(name) for name in payload.faction_names if name}
            for item in artifact.characters:
                if item.faction_name and character_name_key(item.faction_name) not in allowed:
                    raise HTTPException(502, f"角色「{item.name}」的势力「{item.faction_name}」不在需求单里，本批次未保存")
    ensure_character_assignments(artifact, context, core=core)
    returned = [item.character_id for item in artifact.reused_characters]
    if Counter(returned) != Counter(selected):
        raise HTTPException(502, "模型返回的复用角色与勾选不符，本批次未保存")
    if outline_id is not None:
        validate_profiles([*artifact.characters, *artifact.reused_characters], context, volume_id)
    elif any(item.volume_profiles for item in artifact.characters):
        raise HTTPException(502, "尚无指定大纲，不能保存虚构的分卷角色档案")
    emit_generation_event("status", message="角色设定校验通过，正在整批保存角色…")
    return await run_in_threadpool(save_characters, engine, project_id, artifact, sources, volume_id, legacy_assignments)


def latest_outline_id(engine, project_id):
    outline = tables["novel_outline"]
    with transaction(engine) as connection:
        return connection.scalar(select(outline.c.id).where(outline.c.project_id == project_id).order_by(
            outline.c.version_no.desc(), outline.c.id.desc()).limit(1))


@router.post("/projects/{project_id}/characters/core", response_model=CharacterReceipt, status_code=201,
             summary="生成唯一的一位男主和一位女主")
async def write_core_characters(project_id: RowId, payload: CoreCharacterRequest, user: CurrentAccount, engine: Database):
    return await create_characters(project_id, None, payload, user, engine)


@router.post("/characters/{character_id}/regenerate", summary="按补充要求重新生成已有角色档案")
async def regenerate_character(character_id: RowId, payload: WritingInput,
                               user: CurrentAccount, engine: Database):
    project_id = await run_in_threadpool(task_project, engine, "novel_character", character_id, user.id)
    async with novel_session() as session:
        character = await read(session, "character", character_id)
        context = await project_context(session, project_id)
        context["target_character"] = excerpt(character, "id", "name", "role", "summary", "personality",
                                               "background", "goal", "motivation", "weakness",
                                               "character_arc", "abilities", limit=5000)
    emit_generation_event("status", message="正在根据补充要求重写角色档案…")
    artifact = await generate(agents.CHARACTER_REVISER, context, payload)
    with transaction(engine) as connection:
        saved = connection.execute(select(tables["novel_character"]).where(
            tables["novel_character"].c.id == character_id)).mappings().one_or_none()
        if saved is None or saved["project_id"] != project_id:
            raise HTTPException(409, "角色已发生变化，请刷新后重试")
        values = {key: value for key, value in artifact.model_dump().items() if value not in ("", None)}
        # 档案改了，分卷档案与人物进展可能已过期；标记出来，重算后自动清除。
        connection.execute(update(tables["novel_character"]).where(
            tables["novel_character"].c.id == character_id).values(profile_stale=True, **values))
    emit_generation_event("status", message="角色档案已重新保存；分卷档案与人物进展可能需要重算。")
    return {"character_id": character_id, "name": character["name"], "profile_stale": True}


@router.post("/characters/{character_id}/regenerate/tasks", status_code=202, summary="后台重新生成已有角色档案")
async def start_regenerate_character(character_id: RowId, payload: WritingInput,
                                     user: CurrentAccount, engine: Database):
    project_id = await run_in_threadpool(task_project, engine, "novel_character", character_id, user.id)
    async def operation():
        return await regenerate_character(character_id, payload, user, engine)
    job = generation_jobs.store.start(
        account_id=user.id, key=f"character-regenerate:{character_id}:{uuid4().hex}",
        kind="characters", title="重新生成角色档案", project_id=project_id,
        resource_id=character_id,
        request={"character_id": character_id, "instruction": payload.instruction, "model": payload.model},
        operation=operation)
    return job.summary()


@router.post("/outlines/{outline_id}/characters/supporting", response_model=CharacterReceipt, status_code=201,
             summary="根据大纲生成其余配角")
async def write_supporting_characters(outline_id: RowId, payload: SupportingCharacterRequest,
                                      user: CurrentAccount, engine: Database):
    project_id = await run_in_threadpool(task_project, engine, "novel_outline", outline_id, user.id)
    return await create_characters(project_id, outline_id, payload, user, engine)


@router.post("/projects/{project_id}/characters/core/tasks", status_code=202, summary="后台生成唯一的一位男主和一位女主")
async def start_core_characters(project_id: RowId, payload: CoreCharacterRequest, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    if payload.outline_id is not None:
        related_project = await run_in_threadpool(task_project, engine, "novel_outline", payload.outline_id, user.id)
        if related_project != project_id:
            raise HTTPException(404, "所选大纲不属于当前小说")
        if payload.volume_id is not None:
            await run_in_threadpool(require_resource, engine, "novel_outline_volume", payload.volume_id, user.id)
            with transaction(engine) as connection:
                relation = tables["novel_outline_volume"]
                belongs = connection.scalar(select(relation.c.outline_id).where(relation.c.id == payload.volume_id))
            if belongs != payload.outline_id:
                raise HTTPException(404, "目标分卷不属于当前大纲")
    return generation_jobs.store.start(account_id=user.id, key=f"characters:core:{project_id}", kind="characters",
        title="生成男女主", project_id=project_id, resource_id=payload.outline_id or project_id,
        operation=lambda: write_core_characters(project_id, payload, user, engine)).summary()


@router.post("/outlines/{outline_id}/characters/supporting/tasks", status_code=202, summary="后台生成大纲配角")
async def start_supporting_characters(outline_id: RowId, payload: SupportingCharacterRequest,
                                      user: CurrentAccount, engine: Database):
    project_id = await run_in_threadpool(task_project, engine, "novel_outline", outline_id, user.id)
    return generation_jobs.store.start(account_id=user.id, key=f"characters:supporting:{outline_id}:{payload.volume_id}", kind="characters",
        title="根据大纲补充配角", project_id=project_id, resource_id=outline_id,
        operation=lambda: write_supporting_characters(outline_id, payload, user, engine)).summary()


async def volume_context(session, volume_id):
    volume = await read(session, "outline_volume", volume_id)
    outline = await read(session, "outline", volume["outline_id"])
    context = await project_context(session, outline["project_id"])
    context["outline"] = excerpt(outline, "id", "summary", "central_conflict", "themes")
    context["volume"] = excerpt(volume, "id", "volume_number", "title", "summary", "protagonist_goal", "main_conflict",
                                "climax", "ending_hook",
                                "target_word_min", "target_word_max", "plot_progression")
    context["volume_characters"] = await all_context_rows(session, "volume_character", volume_id=volume_id)
    beats = await listing(session, "plot_beat", volume_id=volume_id, limit=12)
    context["plot_beats"] = [excerpt(item, "id", "sort_order", "title", "summary", "foreshadowing", "phase", "target_words", "next_volume_foreshadow", limit=700)
                             | {"node_label": f"第{volume['volume_number']}卷第{index}节点"}
                             for index, item in enumerate(sorted(beats, key=lambda row: (row.get("sort_order") or 0,
                                                                                       row["id"])), 1)]
    return context


def chapter_carry_over(row):
    """下一章承接用的摘要与结尾：优先"实际发生了什么"的事后摘要。"""
    summary = (row.get("actual_summary") or "").strip() or (row.get("summary") or "")
    return {"chapter_number": row.get("chapter_number"), "title": row.get("title") or "",
            "summary": summary, "ending": (row.get("content") or "")[-1200:]}


async def previous_chapter(session, project_id, number):
    if number <= 1:
        return None
    rows = await listing(session, "chapter", project_id=project_id, chapter_number=number - 1, limit=1)
    if not rows:
        return None
    return chapter_carry_over(rows[0])


def chapter_plan_range(volume: dict) -> dict:
    """Derive a whole-volume chapter range from its word budget and 2500–3500 chars/chapter."""
    word_min = int(volume.get("target_word_min") or 0)
    word_max = int(volume.get("target_word_max") or 0)
    if not word_min and not word_max:
        return {"min": 1, "max": 80, "target": None}
    low = max(1, ceil(word_min / 3500)) if word_min else 1
    high = max(low, ceil(word_max / 2500)) if word_max else max(low, low)
    midpoint = ((word_min or word_max) + (word_max or word_min)) / 2
    target = max(low, min(high, round(midpoint / 3000)))
    return {"min": low, "max": high, "target": target}


def chapter_plan_summary_range(volume: dict, total: int) -> dict | None:
    """章节规划摘要的字数区间：本章正文目标的 1/5—2/5；分卷没有字数预算时不校验。"""
    word_min = int(volume.get("target_word_min") or 0)
    word_max = int(volume.get("target_word_max") or 0)
    if not word_min and not word_max:
        return None
    count = max(1, int(total or 1))
    words = ((word_min or word_max) + (word_max or word_min)) / 2 / count
    words = max(500, words)
    low = max(200, ceil(words * 0.2))
    high = max(low + 100, int(words * 0.4))
    return {"min_chars": low, "max_chars": high, "chapter_words": round(words)}


def chapter_plan_summary_problem(summary, limits: dict | None) -> str | None:
    """校验单章规划摘要是否落在 1/5—2/5 区间；返回问题说明或 None。"""
    if not limits:
        return None
    text = clean_chapter_summary(summary)
    length = len(text)
    low = int(limits.get("min_chars") or 0)
    high = int(limits.get("max_chars") or 0)
    if low and length < low:
        return f"章节规划摘要 {length} 字，少于下限 {low} 字（本章正文目标约 {limits.get('chapter_words')} 字）"
    if high and length > high:
        return f"章节规划摘要 {length} 字，超过上限 {high} 字（本章正文目标约 {limits.get('chapter_words')} 字）"
    return None


def plan_summaries_problem(chapters, limits: dict | None) -> str | None:
    for index, chapter in enumerate(chapters, 1):
        problem = chapter_plan_summary_problem(chapter.summary, limits)
        if problem:
            return f"第 {index} 章：{problem}"
    return None


def chapter_plan_theme_problem(theme: str) -> str | None:
    length = len(clean_chapter_summary(theme))
    if length < 30 or length > 70:
        return f"章节主题 {length} 字，需在 30—70 字之间"
    return None


def plan_themes_problem(chapters) -> str | None:
    for index, chapter in enumerate(chapters, 1):
        theme = getattr(chapter, "theme", "")
        if not theme:
            continue
        problem = chapter_plan_theme_problem(theme)
        if problem:
            return f"第 {index} 章：{problem}"
        problem = chapter_plan_visible_problem(chapter)
        if problem:
            return f"第 {index} 章：{problem}"
    return None


_VISIBLE_ID_RE = re.compile(
    r"(?:#\s*\d+|(?:ID|id)\s*[:：]?\s*\d+|"
    r"(?:角色|人物|伏笔|章节|剧情节点|分卷)\s*(?:ID|id|编号)\s*[:：]?\s*\d+)")


def chapter_plan_visible_problem(item) -> str | None:
    """章节规划面向用户的文本不能泄露内部 ID。"""
    texts = [getattr(item, "theme", "") or ""]
    for entry in getattr(item, "cast", []) or []:
        texts.append(str(getattr(entry, "action", "") or ""))
        name = str(getattr(entry, "name", "") or "").strip()
        if name.isdigit():
            return "出场角色不能只写数字编号，必须写角色名"
    for scene in getattr(item, "scenes", []) or []:
        texts.append(str(getattr(scene, "action", "") or ""))
        for line in getattr(scene, "dialogue", []) or []:
            speaker = str(getattr(line, "speaker", "") or "").strip()
            if speaker.isdigit():
                return "场景对白的说话人不能使用数字 ID，必须写角色名"
            texts.extend([speaker, str(getattr(line, "line", "") or "")])
    for text in texts:
        if _VISIBLE_ID_RE.search(text):
            return "章节规划文本中不能出现角色/伏笔/章节等内部 ID"
    return None


# 正文生成后的字数校验：把分卷预算折算成每章区间，超出时按章节规划修复。
LENGTH_FIX_ATTEMPTS = 2
CHAPTER_MIN_CHARS = 100
CHAPTER_MAX_CHARS = 30000
TARGET_LENGTH_TOLERANCE = 0.10


def chapter_word_range(engine, chapter):
    """按所属分卷的字数预算折算本章允许的字数区间；分卷没设预算时不校验。"""
    volume_id = chapter.get("volume_id")
    if volume_id is None:
        return None
    volume, chapter_table = tables["novel_outline_volume"], tables["novel_chapter"]
    with transaction(engine) as connection:
        row = connection.execute(select(volume.c.target_word_min, volume.c.target_word_max)
                                 .where(volume.c.id == volume_id)).mappings().first()
        if row is None:
            return None
        budget_min, budget_max = int(row["target_word_min"] or 0), int(row["target_word_max"] or 0)
        if not budget_min and not budget_max:
            return None
        count = connection.scalar(select(func.count()).select_from(chapter_table)
                                  .where(chapter_table.c.volume_id == volume_id)) or 0
    count = max(1, int(count))
    low = ceil(budget_min / count) if budget_min else CHAPTER_MIN_CHARS
    high = budget_max // count if budget_max else CHAPTER_MAX_CHARS
    low = max(CHAPTER_MIN_CHARS, min(low, CHAPTER_MAX_CHARS))
    high = max(low, min(high or CHAPTER_MAX_CHARS, CHAPTER_MAX_CHARS))
    return {"min": low, "max": high, "chapter_count": count}


def draft_word_range(engine, chapter, target_characters):
    """初稿的权威长度区间：分卷预算优先；没有预算时按本次目标篇幅 ±10%。"""
    volume_range = chapter_word_range(engine, chapter)
    if volume_range:
        return volume_range
    target = int(target_characters or 0)
    if target <= 0:
        return None
    low = max(CHAPTER_MIN_CHARS, ceil(target * (1 - TARGET_LENGTH_TOLERANCE)))
    high = min(CHAPTER_MAX_CHARS, max(low, ceil(target * (1 + TARGET_LENGTH_TOLERANCE))))
    return {"min": low, "max": high}


async def fit_chapter_length(context, content, word_range, payload):
    """字数不在区间内时按章节规划扩写/压缩；修复失败保留上一版，绝不丢正文。"""
    notes = []
    if not word_range:
        return content, notes
    low, high = word_range["min"], word_range["max"]
    for attempt in range(1, LENGTH_FIX_ATTEMPTS + 1):
        chars = visible_length(content)
        if low <= chars <= high:
            break
        action = "扩写" if chars < low else "压缩"
        emit_generation_event("status", message=f"正文 {chars} 字，不在 {low}—{high} 字区间，正在按章节规划{action}"
                                                f"（第 {attempt} 次）…")
        fix_context = {**context, "draft": {"content": content, "chars": chars},
                       "word_range": {"min": low, "max": high}}
        try:
            artifact = await generate(agents.DRAFT_LENGTH_FIX, fix_context, payload)
        except HTTPException as exc:
            notes.append(f"第 {attempt} 次{action}失败（{exc.detail}），保留上一版正文")
            break
        content = artifact.content
        notes.append(f"第 {attempt} 次{action}后 {visible_length(content)} 字")
    chars = visible_length(content)
    if not low <= chars <= high:
        notes.append(f"正文 {chars} 字仍不在 {low}—{high} 字区间，已按实际字数保存")
    return content, notes


async def plan_context(session, volume_id, start, next_number=None):
    context = await volume_context(session, volume_id)
    project_id = context["project"]["id"]
    if await listing(session, "chapter", project_id=project_id, chapter_number=start, limit=1):
        hint = f"本项目下一个可用章号是 {next_number}。" if next_number else ""
        raise HTTPException(409, f"章号 {start} 已被使用，请选择未使用的章号。{hint}")
    context["chapter_plan_range"] = chapter_plan_range(context["volume"])
    context["previous_chapter"] = await previous_chapter(session, project_id, start)
    return context


def next_free_chapter_number(engine, project_id):
    """下一个可用章号按全书最大章号 + 1 计算。"""
    chapter = tables["novel_chapter"]
    with engine.connect() as connection:
        highest = connection.scalar(select(func.max(chapter.c.chapter_number)).where(
            chapter.c.project_id == project_id))
    return int(highest or 0) + 1


@router.get("/projects/{project_id}/chapter-plan/next", summary="查询下一个可用章号")
async def next_chapter_number(project_id: RowId, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    return {"next_chapter_number": await run_in_threadpool(next_free_chapter_number, engine, project_id)}


async def chapter_context(session, chapter_id, review, rewrite=False):
    chapter = await read(session, "chapter", chapter_id)
    if rewrite and not chapter["content"].strip():
        raise HTTPException(409, "该章节还没有正文，请先生成正文后再重写")
    if review and not chapter["content"].strip():
        raise HTTPException(409, "该章节还没有可审读的正文")
    if not review and not rewrite:
        require_empty_plan(chapter)
    if chapter["volume_id"] is not None:
        context = await volume_context(session, chapter["volume_id"])
    else:
        context = await project_context(session, chapter["project_id"])
    if (not review or rewrite) and not context["characters"]:
        raise HTTPException(409, "尚未生成角色信息，请先在角色页面设置数量并生成角色，再生成正文")
    if len(chapter["summary"]) > 8000:
        raise HTTPException(422, "章节摘要超过单次写作上限 8000 字符")
    context["chapter"] = {key: chapter[key] for key in ("id", "project_id", "volume_id", "chapter_number", "title", "summary", "opening_type", "hook_type", "hook_strength") if key in chapter}
    context["chapter"]["plan"] = chapter.get("plan") or {}
    context["character_constraints"] = character_constraints(context.get("characters") or [])
    context["previous_chapter"] = await previous_chapter(session, chapter["project_id"], chapter["chapter_number"])
    context["character_progress"] = []
    while True:
        page = await call_novel_tool(session, "list_novel_character_progress", {
            "project_id": chapter["project_id"], "before_chapter_number": chapter["chapter_number"],
            "latest": True, "limit": 100, "offset": len(context["character_progress"]),
        })
        context["character_progress"].extend(page["items"])
        if not page["has_more"]:
            break
        if not page["items"] or len(context["character_progress"]) >= 500:
            raise HTTPException(422, "人物正文进展档案过多，请精简单个项目的角色数量")
    if review or rewrite:
        if len(chapter["content"]) > 30000:
            raise HTTPException(422, "正文超过单次处理上限 30000 字符")
        context["chapter"]["content"] = chapter["content"]
    if rewrite:
        context["chapter"].update({key: chapter[key] for key in ("project_id", "volume_id", "status")})
    if len(json.dumps(context, ensure_ascii=False, default=str)) > 200000:
        raise HTTPException(422, "章节与人物资料超过单次容量，请精简档案后重试")
    return context


def character_constraints(rows):
    """把人物档案里不能违背的年龄/外貌/能力边界抽成正文生成硬约束。"""
    result = []
    for row in rows or []:
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        items = []
        if row.get("age"):
            items.append(f"年龄固定为 {row['age']}")
        if row.get("gender"):
            items.append(f"性别固定为 {row['gender']}")
        if row.get("appearance"):
            items.append(f"外貌与随身物固定：{str(row['appearance'])[:500]}")
        if row.get("abilities"):
            items.append(f"能力边界固定：{str(row['abilities'])[:500]}")
        if row.get("weakness"):
            items.append(f"弱点固定：{str(row['weakness'])[:300]}")
        if row.get("speech_style"):
            items.append(f"说话风格固定：{str(row['speech_style'])[:300]}")
        if items:
            result.append({"name": name, "constraints": items})
    return result


async def character_progress_context(session, chapter_id):
    """Load a saved chapter for standalone character-progress analysis."""
    context = await chapter_context(session, chapter_id, True)
    chapter = await read(session, "chapter", chapter_id)
    context["chapter"]["status"] = chapter["status"]
    return context


async def load_context(loader, *args):
    problem = None
    try:
        async with novel_session() as session:
            try:
                return await loader(session, *args)
            except (HTTPException, NovelToolError) as exc:
                problem = exc
    except Exception as exc:
        logger.exception("写作资料连接失败：异常类型=%s", type(exc).__name__)
        raise HTTPException(503, "无法连接小说 MCP 服务") from None
    if isinstance(problem, HTTPException):
        raise problem
    raise HTTPException(problem.status, "相关小说记录不存在" if problem.status == 404 else str(problem)) from None


TREND_FIELD_LABELS = {
    "overview": "总览", "ideas": "推荐方案", "genre": "类型", "setting": "时代背景",
    "power_system": "力量体系", "cheat": "金手指", "protagonist": "主角设定", "goal": "主角目标",
    "tone": "基调", "length": "篇幅", "title": "参考书名", "premise": "一句话梗概",
    "core_conflict": "核心冲突", "discussion_hook": "话题点", "selling_points": "卖点",
    "reference_topics": "参考热点", "risks": "风险提示",
}


def trend_problem(fields: list[str]) -> str:
    """把 Schema 字段路径转成作者看得懂的说明。"""
    if not fields:
        return "缺少必要内容"
    parts = fields[0].split(".")
    label = TREND_FIELD_LABELS.get(parts[-1], parts[-1])
    if len(parts) >= 3 and parts[0] == "ideas":
        try:
            index = int(parts[1]) + 1
        except ValueError:
            index = 0
        if index:
            return f"第 {index} 条推荐的{label}不符合要求"
    return f"{label}不符合要求"


async def generate(role, context, payload):
    try:
        profile = resolve_profile(payload.model)
    except ModelProfileError as exc:
        raise HTTPException(422, str(exc)) from None
    try:
        request = payload.model_dump()
        # 模型配置只用于选择调用参数，不进入发给模型的资料。
        request.pop("model", None)
        # 「深度思考」开关通过 ContextVar 传给智能体，也不进资料。
        thinking = request.pop("thinking", None)
        # 初稿的字数权威是 word_range，不再把旧的 target_characters 一起塞给模型。
        if role in (agents.DRAFT, agents.DRAFT_LENGTH_FIX):
            request.pop("target_characters", None)
        # Keep omitted theme fields out of the context for older callers while
        # agents.generate supplies the backwards-compatible default guidance.
        if isinstance(payload, OutlineRequest) and "outline_theme" not in payload.model_fields_set:
            request.pop("outline_theme", None)
        token = THINKING_MODE.set(thinking)
        try:
            return await run_in_threadpool(agents.generate, role, {**context, "request": request}, profile)
        finally:
            THINKING_MODE.reset(token)
    except (OutlineSkillError, ProseSkillError) as exc:
        raise HTTPException(503, str(exc)) from None
    except (APITimeoutError, httpx.TimeoutException):
        logger.warning("模型请求超时：任务=%s", role.title)
        raise HTTPException(504, "模型响应超时，请稍后重试") from None
    except (APIConnectionError, httpx.RequestError):
        logger.warning("模型网关连接失败：任务=%s，主机=%s", role.title,
                       endpoint_host(profile.base_url))
        raise HTTPException(502, "无法连接模型网关，请检查网络或模型服务配置") from None
    except APIStatusError as exc:
        host = endpoint_host(profile.base_url)
        model_name = profile.model
        reason = safe_error_reason(exc)
        logger.warning("模型网关请求失败：任务=%s，模型=%s，主机=%s，状态码=%s，原因=%s",
                       role.title, model_name, host, exc.status_code, reason or "未提供")
        if exc.status_code in (401, 403):
            detail = (f"模型网关拒绝了访问（{exc.status_code}）：请检查 API 密钥、模型权限或 IP 白名单，"
                      "也可在生成时改用其他已配置模型")
        elif exc.status_code == 429:
            detail = "模型网关限制了请求，请稍后重试或检查额度"
        elif exc.status_code >= 500:
            detail = f"模型服务 {host} 返回 {exc.status_code}，上游暂时不可用，请稍后重试或切换模型"
        else:
            detail = (f"模型网关拒绝了生成请求（{exc.status_code}）：{reason or '未提供原因'}；"
                      f"模型={model_name}，服务={host}。请检查模型和服务地址配置")
        raise HTTPException(502, detail) from None
    except IncompleteGenerationError as exc:
        raise HTTPException(502, str(exc)) from None
    except ValidationError as exc:
        fields = [".".join(str(part) for part in error["loc"]) for error in exc.errors(include_input=False)]
        logger.warning("模型输出未通过内容校验：任务=%s，字段=%s", role.title, fields[:3])
        if role is agents.TREND_ANALYST:
            raise HTTPException(502, f"模型返回的题材格式不符合要求：{trend_problem(fields)}，请重试生成") from None
        raise HTTPException(502, "模型已返回内容，但格式未通过校验，请重试生成") from None
    except Exception as exc:
        logger.warning("写作智能体生成失败：任务=%s，异常类型=%s", role.title, type(exc).__name__)
        raise HTTPException(502, "模型生成失败或未返回有效的小说内容") from None


async def generate_outline_with_brief(role, payload: OutlineRequest, context: dict):
    """生成大纲并按规划简报做一次确定性对照；不合规就带违规项重试一次。"""
    artifact = await generate(role, context, payload)
    check = validate_outline_brief(artifact, payload.brief)
    if check and check.get("failed"):
        hint = brief_violation_hint(check)
        emit_generation_event("status", message=f"大纲未满足规划简报（{hint}），正在按简报重试一次…")
        logger.info("大纲未满足规划简报，按违规项重试一次：%s", hint[:300])
        retry_payload = payload.model_copy(update={
            "instruction": (f"{payload.instruction}\n上次输出未满足规划简报：{hint}。"
                            "请保持其余内容不变，逐条修正后重新输出完整大纲。").strip()[:2000]})
        artifact = await generate(role, {**context, "brief_violations": hint}, retry_payload)
        check = validate_outline_brief(artifact, payload.brief)
    return artifact, check


def resolved_volume_budget(payload, project: dict, volume_number: int) -> dict | None:
    """按全书总字数与比例串解析本卷预算；未提供总字数/比例时返回 None（沿用旧口径）。"""
    ratio = str(payload.volume_ratio or project.get("volume_ratio") or "").strip()
    total = int(payload.total_word_count or 0)
    if not total and ratio:
        total = int(project.get("target_word_count") or 0)
    if not total:
        return None
    if not ratio and int(payload.volume_count or 1) <= 1 and not payload.total_word_count:
        return None
    try:
        return split_volume_budget(total, volume_number, ratio, int(payload.volume_count or 1))
    except VolumeBudgetError as exc:
        raise HTTPException(422, str(exc)) from exc


def apply_volume_budget(payload: OutlineRequest, budget: dict | None) -> OutlineRequest:
    """把解析出的本卷预算写回请求，后续 prompt/保存都只看到本卷区间。"""
    if not budget:
        return payload
    return payload.model_copy(update={"target_word_min": budget["min"], "target_word_max": budget["max"]})


@router.post("/projects/{project_id}/outline", response_model=OutlineReceipt, status_code=201, summary="生成并保存单卷小说大纲")
async def write_outline(project_id: RowId, payload: OutlineRequest, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    volume_number = payload.volume_number or await run_in_threadpool(next_volume_number, engine, project_id)
    context = await load_context(project_context, project_id)
    budget = resolved_volume_budget(payload, context.get("project") or {}, volume_number)
    payload = apply_volume_budget(payload, budget)
    context["volume_plan"] = {"volume_number": volume_number,
                              "theme": payload.volume_theme.strip() or payload.instruction.strip()}
    if budget:
        context["volume_plan"].update({
            "volume_count": budget["volume_count"],
            "word_budget": budget["budget"],
            "chapter_estimate": f"{budget['chapter_min']}—{budget['chapter_max']} 章",
        })
        emit_generation_event(
            "status",
            message=f"全书 {int(payload.total_word_count or (context.get('project') or {}).get('target_word_count') or 0):,} 字，"
                    f"按 {payload.volume_ratio} 分卷；本卷第 {volume_number} 卷预算 {budget['budget']:,} 字"
                    f"（约 {budget['chapter_target']} 章）。")
    context["outline_plan"] = {
        "target_word_min": payload.target_word_min,
        "target_word_max": payload.target_word_max,
        "plot_progression": payload.plot_progression,
    }
    if payload.brief:
        context["plan_brief"] = payload.brief
        if not payload.plot_progression:
            context["outline_plan"]["plot_progression"] = brief_plot_progression(payload.brief)
    artifact, brief_check = await generate_outline_with_brief(agents.OUTLINE, payload, context)
    if len(artifact.volumes) != 1:
        raise HTTPException(502, "每次只生成一卷大纲，模型返回了多个分卷，结果未保存")
    if (isinstance(payload.brief, dict) and payload.brief.get("strict")
            and brief_check and brief_check.get("failed")):
        raise HTTPException(502, "大纲未通过规划简报的严格校验："
                                 f"{brief_violation_hint(brief_check)}；结果未保存")
    # 大纲只负责剧情结构；伏笔统一由章节规划写入伏笔表并更新状态。
    artifact = artifact.model_copy(update={"volumes": [
        volume.model_copy(update={"foreshadows": []}) for volume in artifact.volumes]})
    emit_generation_event("status", message="单卷大纲校验通过，正在保存大纲与分卷…")
    settings = payload.model_dump(include={"target_word_min", "target_word_max", "plot_progression"})
    settings["plan_brief"] = payload.brief
    settings["volume_ratio"] = payload.volume_ratio or str((context.get("project") or {}).get("volume_ratio") or "")
    settings["total_word_count"] = int(payload.total_word_count or 0)
    if budget:
        settings["volume_budgets"] = {volume_number: (budget["min"], budget["max"])}
    receipt = await run_in_threadpool(save_outline, engine, project_id, artifact, (),
                                      volume_number, settings)
    attached_ids = []
    if payload.brief and payload.brief.get("must_cast"):
        attached_ids = await run_in_threadpool(attach_cast_to_volume, engine, project_id,
                                               receipt.volume_ids[0], payload.brief.get("must_cast"))
        if attached_ids:
            emit_generation_event("status", message=f"已把 {len(attached_ids)} 位预生成角色接入本卷戏份。")
    if attached_ids and payload.brief.get("auto_profiles", True):
        try:
            # 延迟导入：角色档案接口依赖本模块的 generate，放函数内避免模块级循环。
            from api.novel_character_profile_api import start_profiles
            from api.writing_schemas import CharacterProfileRequest
            await start_profiles(
                receipt.volume_ids[0],
                CharacterProfileRequest(character_ids=attached_ids, model=payload.model,
                                        thinking=payload.thinking),
                user, engine)
            emit_generation_event("status", message=f"已提交 {len(attached_ids)} 位角色的阶段档案任务。")
        except Exception as exc:
            logger.warning("自动生成角色阶段档案任务失败：异常类型=%s", type(exc).__name__)
    if brief_check is not None:
        if payload.brief and payload.brief.get("must_cast"):
            brief_check = {**brief_check,
                           "cast_expected": len(payload.brief.get("must_cast") or []),
                           "cast_attached": len(attached_ids)}
        if receipt.volume_ids:
            await run_in_threadpool(update_plan_brief, engine, receipt.volume_ids[0], brief_check=brief_check)
        receipt = receipt.model_copy(update={"brief_check": brief_check})
    return receipt


PLAN_ATTEMPTS = 2


async def plan_single_chapter(context, index, total, start_chapter, previous, payload,
                              engine, project_id, hint=""):
    """只规划一章；返回 (item, problem)，problem 为 None 表示通过校验。"""
    request = payload
    if hint:
        request = payload.model_copy(update={
            "instruction": f"{payload.instruction}\n上一次输出未通过校验：{hint}".strip()})
    number = start_chapter + index - 1
    usage = await run_in_threadpool(chapter_plan_usage_for_project, engine, project_id, number)
    chapter_context = {
        **context,
        "chapter_plan": {"index": index, "total": total, "chapter_number": number,
                         "used_titles": usage["titles"], "used_themes": usage["recent_themes"]},
        "previous_chapters": previous,
    }
    try:
        item = await generate(agents.PLAN_CHAPTER, chapter_context, request)
    except HTTPException as exc:
        return None, str(exc.detail)
    if not (item.title or "").strip():
        return None, "章节标题为空"
    if not clean_chapter_summary(item.summary).strip():
        return None, "章节规划摘要为空"
    uniqueness = chapter_plan_uniqueness_problem(
        item.title, clean_chapter_summary(item.theme or ""), usage)
    if uniqueness:
        return None, uniqueness
    if item.theme:
        problem = chapter_plan_theme_problem(item.theme)
    else:
        # 旧格式章节只保留摘要兼容，不再按长摘要长度卡新规划。
        problem = None
    if not problem:
        problem = chapter_plan_visible_problem(item)
    if problem:
        return None, problem
    return item, None


def volume_chapter_numbers(engine, volume_id):
    chapter = tables["novel_chapter"]
    with engine.connect() as connection:
        return sorted(int(value) for value in connection.scalars(
            select(chapter.c.chapter_number).where(chapter.c.volume_id == volume_id)).all())


def missing_chapter_numbers(engine, volume_id, total):
    """本卷缺号：优先用分卷记录的计划区间，旧数据回退到「首个章号 + 预规划章数」。"""
    volume, chapter = tables["novel_outline_volume"], tables["novel_chapter"]
    numbers = volume_chapter_numbers(engine, volume_id)
    with engine.connect() as connection:
        row = connection.execute(select(volume.c.planned_chapter_start, volume.c.planned_chapter_end)
                                 .where(volume.c.id == volume_id)).mappings().first()
    start = int(row["planned_chapter_start"]) if row and row["planned_chapter_start"] else 0
    end = int(row["planned_chapter_end"]) if row and row["planned_chapter_end"] else 0
    if not start or end < start:
        # 旧数据没有记录区间：按首个已存在章号 + 预规划章数推算。
        if not numbers:
            return {"first": None, "missing": []}
        start, end = numbers[0], numbers[0] + max(1, int(total)) - 1
    return {"first": start, "missing": [value for value in range(start, end + 1) if value not in set(numbers)]}


async def plan_chapter_operation(context, index, total, first_number, previous, payload, engine,
                                 project_id, volume_id, number):
    """单章规划子任务：生成 → 校验（最多重试）→ 保存；失败只返回说明。"""
    item, problem = await plan_single_chapter(context, index, total, first_number, previous, payload,
                                              engine, project_id)
    for attempt in range(2, PLAN_ATTEMPTS + 1):
        if item is not None:
            break
        emit_generation_event("status", message=f"第 {number} 章未通过校验（{problem}），正在重试（第 {attempt} 次）…")
        item, problem = await plan_single_chapter(context, index, total, first_number, previous, payload,
                                                  engine, project_id, hint=problem or "")
    if item is None:
        raise HTTPException(502, f"第 {number} 章：{problem or '模型没有返回可用规划'}")
    try:
        entry, linked = await run_in_threadpool(save_planned_chapter, engine, project_id, volume_id, number, item)
    except HTTPException as exc:
        raise HTTPException(exc.status_code, f"第 {number} 章：{exc.detail}")
    emit_generation_event("status", message=f"第 {number} 章已保存。")
    return {"saved": True, "entry": entry, "linked": linked,
            "summary": clean_chapter_summary(item.theme or item.summary)}


def _plan_context_row(row):
    plan = row.get("plan") if isinstance(row.get("plan"), dict) else {}
    return {
        "chapter_number": row.get("chapter_number"),
        "title": row.get("title") or "",
        "theme": plan.get("theme") or row.get("summary") or "",
        "cast": plan.get("cast") or [],
        "scenes": plan.get("scenes") or [],
        "contract": plan.get("contract") or {},
        "actual_summary": row.get("actual_summary") or "",
        "content_tail": str(row.get("content") or "")[-800:],
    }


def chapter_contract_ai_context(engine, chapter_id: int, project_id: int) -> dict:
    """章节契约智能体的输入：前章、本章规划、后章/本卷后续节点。"""
    chapter, volume = tables["novel_chapter"], tables["novel_outline_volume"]
    project, beat = tables["novel_project"], tables["novel_plot_beat"]
    with engine.begin() as connection:
        json_columns = legacy_json_columns(connection, chapter.name)
        current_raw = connection.execute(select(chapter).where(
            chapter.c.id == chapter_id, chapter.c.project_id == project_id)).mappings().first()
        if current_raw is None:
            raise HTTPException(404, "章节不存在")
        current = response_row(current_raw, json_columns)
        previous_raw = connection.execute(select(chapter).where(
            chapter.c.project_id == project_id,
            chapter.c.chapter_number < current["chapter_number"]).order_by(
            chapter.c.chapter_number.desc()).limit(1)).mappings().first()
        next_raw = connection.execute(select(chapter).where(
            chapter.c.project_id == project_id,
            chapter.c.chapter_number > current["chapter_number"]).order_by(
            chapter.c.chapter_number.asc()).limit(1)).mappings().first()
        previous = response_row(previous_raw, json_columns) if previous_raw else None
        next_row = response_row(next_raw, json_columns) if next_raw else None
        project_row = connection.execute(select(project).where(
            project.c.id == project_id)).mappings().first()
        volume_row = None
        if current.get("volume_id"):
            volume_row = connection.execute(select(volume).where(
                volume.c.id == current["volume_id"])).mappings().first()
        plot_beats = connection.execute(select(beat).where(
            beat.c.volume_id == current.get("volume_id")).order_by(beat.c.sort_order)).mappings().all() \
            if current.get("volume_id") else []
    return {
        "project": {key: project_row.get(key) for key in ("id", "title", "genre", "tone", "premise")}
        if project_row else None,
        "volume": dict(volume_row) if volume_row else None,
        "plot_beats": [{"title": row.get("title"), "summary": row.get("summary"),
                        "foreshadowing": row.get("foreshadowing")}
                       for row in plot_beats[:12]],
        "chapter_plan": _plan_context_row(current),
        "previous_chapter": _plan_context_row(previous) if previous else None,
        "next_chapter": _plan_context_row(next_row) if next_row else None,
    }


async def generate_chapter_contract(chapter_id: int, project_id: int, payload, engine):
    context = await run_in_threadpool(chapter_contract_ai_context, engine, chapter_id, project_id)
    artifact = await generate(agents.CHAPTER_CONTRACT, context, payload)
    if not all(hasattr(artifact, key) for key in ("previous", "current", "next", "goal")):
        raise HTTPException(502, "章节契约智能体未返回合法契约")
    if _VISIBLE_ID_RE.search(artifact.model_dump_json()):
        raise HTTPException(502, "章节契约文本中不能出现角色/伏笔/章节等内部 ID")
    contract = artifact.model_dump()
    derived = await run_in_threadpool(build_chapter_contract, engine, project_id, chapter_id)
    for key in ("previous", "current", "next", "goal", "must_events", "forbidden_events",
                "reader_learns", "exit_state", "must_not_repeat", "emotion_target"):
        if not contract.get(key) and derived.get(key):
            contract[key] = derived[key]
    contract["entry_state"] = derived.get("entry_state") or contract.get("entry_state") or []
    contract["foreshadows"] = derived.get("foreshadows") or contract.get("foreshadows") or []
    await run_in_threadpool(merge_chapter_plan, engine, chapter_id,
                            contract=contract)
    return artifact


def prefill_chapter_contract(engine, project_id: int, chapter_id: int) -> dict:
    """把章节规划/相邻章节可推导的契约字段立即写入 plan，正文生成失败时也能约束。"""
    plan = load_chapter_plan(engine, chapter_id)
    if not plan.get("theme"):
        return {}
    contract = plan.get("contract") if isinstance(plan.get("contract"), dict) else {}
    derived = build_chapter_contract(engine, project_id, chapter_id)
    changed = False
    for key in ("previous", "current", "next", "goal", "must_events", "forbidden_events",
                "reader_learns", "exit_state", "must_not_repeat", "emotion_target",
                "entry_state", "foreshadows"):
        if not contract.get(key) and derived.get(key):
            contract[key] = derived[key]
            changed = True
    if not contract.get("prefilled"):
        contract["prefilled"] = True
        changed = True
    if changed:
        merge_chapter_plan(engine, chapter_id, contract=contract)
    return contract


def prefill_volume_contracts(engine, project_id: int, volume_id: int) -> None:
    """章节规划开始时先回填本卷已有章节，兼容旧计划/中断续写。"""
    chapter = tables["novel_chapter"]
    with engine.connect() as connection:
        ids = [row[0] for row in connection.execute(
            select(chapter.c.id).where(chapter.c.project_id == project_id,
                                       chapter.c.volume_id == volume_id)).all()]
    for chapter_id in ids:
        prefill_chapter_contract(engine, project_id, chapter_id)


async def refresh_chapter_contract_for_draft(chapter_id, project_id, payload, engine):
    """正文生成前用上一章实际内容刷新当前章节契约；失败不阻断正文。"""
    plan = await run_in_threadpool(load_chapter_plan, engine, chapter_id)
    if not plan.get("theme"):
        return None
    await run_in_threadpool(prefill_chapter_contract, engine, project_id, chapter_id)
    try:
        return await generate_chapter_contract(chapter_id, project_id, payload, engine)
    except Exception as exc:
        logger.warning("章节契约刷新失败：章节=%s，错误=%s", chapter_id, type(exc).__name__)
        return None


async def fill_chapter_contracts(entries, payload, engine, project_id: int) -> list[str]:
    warnings = []
    for entry in entries:
        plan = await run_in_threadpool(load_chapter_plan, engine, entry["chapter_id"])
        if not plan.get("theme"):
            continue
        try:
            await generate_chapter_contract(entry["chapter_id"], project_id, payload, engine)
        except Exception as exc:
            warnings.append(f"第 {entry.get('chapter_number')} 章契约未生成：{exc}")
    return warnings



@router.post("/volumes/{volume_id}/chapter-plan", response_model=ChapterPlanReceipt, status_code=201, summary="生成并保存分卷的章节规划")
async def write_chapter_plan(volume_id: RowId, payload: ChapterPlanRequest, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_outline_volume", volume_id, user.id)
    if payload.start_chapter > 2**32 - 80:
        raise HTTPException(422, "章节规划起始章号超出允许范围")
    project_id = await run_in_threadpool(task_project, engine, "novel_outline_volume", volume_id, user.id)
    if hasattr(engine, "connect"):
        await run_in_threadpool(prefill_volume_contracts, engine, project_id, volume_id)
    try:
        next_number = await run_in_threadpool(next_free_chapter_number, engine, project_id)
    except Exception:
        next_number = None
    context = await load_context(plan_context, volume_id, payload.start_chapter, next_number)
    context["foreshadows"] = await run_in_threadpool(foreshadow_db.list_for_project, engine, project_id)
    # P3：把本卷简报里"计划回收的伏笔"带进章节规划，优先在本卷内收束。
    brief = await run_in_threadpool(load_plan_brief, engine, volume_id)
    strategy = str(brief.get("opening_strategy") or "").strip()
    if strategy:
        context["opening_strategy"] = strategy
    consume_ids = []
    for value in ((brief.get("foreshadow_intent") or {}).get("consume") or []):
        try:
            consume_ids.append(int(value))
        except (TypeError, ValueError):
            continue
    consume_ids = consume_ids[:20]
    plant = [item for item in ((brief.get("foreshadow_intent") or {}).get("plant") or [])
             if isinstance(item, dict) and item.get("title")]
    if consume_ids or plant:
        intent = {}
        if consume_ids:
            by_id = {row["id"]: row for row in context["foreshadows"]}
            intent["consume"] = [{"id": value, "title": (by_id.get(value) or {}).get("title", "")}
                                 for value in consume_ids]
        if plant:
            intent["plant"] = plant[:10]
        context["foreshadow_intent"] = intent
    allowed = context.get("chapter_plan_range") or {"min": 1, "max": 80, "target": None}
    total = int(allowed.get("target") or 0)
    if payload.chapter_count:
        # 续写指定章数：以用户指定为准，不受分卷字数预算限制（导入的书通常没有预算）。
        allowed = {**allowed, "min": 1, "max": 80, "target": payload.chapter_count}
        total = payload.chapter_count
    if not total:
        # 没有字数预算的分卷：沿用整卷一次生成，保持旧行为。
        context["chapter_plan_summary"] = chapter_plan_summary_range(context.get("volume") or {}, 1)
        artifact = await generate(agents.PLAN, context, payload)
        if not (allowed["min"] <= len(artifact.chapters) <= allowed["max"]):
            raise HTTPException(
                502, f"本卷目标字数对应 {allowed['min']}—{allowed['max']} 章，模型返回 {len(artifact.chapters)} 章，结果未保存")
        problem = plan_themes_problem(artifact.chapters) if any(
            getattr(item, "theme", "") for item in artifact.chapters) else None
        if problem:
            raise HTTPException(502, f"章节规划摘要字数不符合要求，结果未保存：{problem}")
        emit_generation_event("status", message="整卷章节规划校验通过，正在保存…")
        await run_in_threadpool(set_planned_range, engine, volume_id, payload.start_chapter,
                                 payload.start_chapter + len(artifact.chapters) - 1)
        receipt = await run_in_threadpool(
            save_chapter_plan, engine, context["project"]["id"], volume_id, payload.start_chapter, artifact)
        contract_warnings = await fill_chapter_contracts(
            [{"chapter_id": item.chapter_id, "chapter_number": item.chapter_number}
             for item in receipt.chapters], payload, engine, context["project"]["id"])
        if contract_warnings:
            receipt = receipt.model_copy(update={
                "warnings": [*receipt.warnings, *contract_warnings][:10]})
        return receipt

    total = max(int(allowed["min"]), min(int(allowed["max"]), total))
    context["chapter_plan_summary"] = chapter_plan_summary_range(context.get("volume") or {}, total)
    if payload.fill_gaps:
        info = await run_in_threadpool(missing_chapter_numbers, engine, volume_id, total)
        if info["first"] is None:
            return ChapterPlanReceipt(project_id=project_id, volume_id=volume_id, chapters=[],
                                      warnings=["本卷还没有规划章节，请使用「规划整卷章节」。"])
        numbers = info["missing"]
        if not numbers:
            return ChapterPlanReceipt(project_id=project_id, volume_id=volume_id, chapters=[],
                                      warnings=["本卷已有章节没有缺号，无需补齐。"])
        first_number = info["first"]
        emit_generation_event("status", message=f"本卷缺 {len(numbers)} 章，开始逐章补齐（全书第 "
                                                f"{numbers[0]}—{numbers[-1]} 章）…")
        action = "补齐"
    else:
        numbers = [payload.start_chapter + index for index in range(total)]
        first_number = payload.start_chapter
        # 先把计划区间写进分卷：即使末尾几章没规划成功，之后也能用「补齐」补回来。
        await run_in_threadpool(set_planned_range, engine, volume_id, payload.start_chapter,
                                 payload.start_chapter + total - 1)
        emit_generation_event("status", message=f"本卷目标字数对应 {total} 章，开始逐章规划…")
        action = "规划"
    entries, warnings, previous, linked_total = [], [], [], 0
    parent_job_id = generation_jobs.current_job_id()
    for number in numbers:
        index = number - first_number + 1
        emit_generation_event("status", message=f"正在{action}第 {index}/{total} 章（全书第 {number} 章）…")
        # 每章一个独立子任务：任务中心和进度页都能单独看到这一章，互不干扰。
        child = generation_jobs.store.start(
            account_id=user.id, key=f"plan-chapter:{volume_id}:{number}:{uuid4().hex}",
            kind="plan_chapter", title=f"章节规划 · 第 {number} 章", project_id=project_id,
            resource_id=volume_id,
            request={"parent_job_id": parent_job_id, "chapter_number": number},
            operation=lambda: plan_chapter_operation(
                context, index, total, first_number, previous, payload, engine, project_id, volume_id, number))
        try:
            await generation_jobs.store.wait(child)
        except HTTPException as exc:
            # 子任务失败只记这一章，继续后面的章节。
            warnings.append(exc.detail)
            continue
        data = child.result or {}
        if not data.get("saved"):
            warnings.append(data.get("warning") or f"第 {number} 章：规划失败")
            continue
        entries.append(data["entry"])
        linked_total += int(data.get("linked") or 0)
        previous = [*previous, {"chapter_number": number, "title": data["entry"]["title"],
                                "summary": (data.get("summary") or "")[:300]}]
        # 本章可能新建了伏笔，后面的章节需要能看到。
        context["foreshadows"] = await run_in_threadpool(foreshadow_db.list_for_project, engine, project_id)
    if not entries:
        reason = warnings[0] if warnings else "模型没有返回可用规划"
        raise HTTPException(502, f"本卷 {len(numbers)} 章均未通过校验，未保存任何章节：{reason}")
    emit_generation_event("status", message=f"章节规划完成：已保存 {len(entries)}/{len(numbers)} 章。")
    contract_warnings = await fill_chapter_contracts(entries, payload, engine, project_id)
    return ChapterPlanReceipt(project_id=project_id, volume_id=volume_id, chapters=entries,
                              foreshadow_count=linked_total, failed_count=len(warnings),
                              warnings=[*warnings, *contract_warnings][:10])


async def attach_chapter_characters(engine, chapter_id, context):
    try:
        ids = set(await run_in_threadpool(chapter_cast_db.ids_for_chapter, engine, chapter_id))
    except Exception:
        logger.warning("章节出场角色读取失败；使用分卷角色资料继续", exc_info=True)
        ids = set()
    context["chapter_characters"] = [
        row for row in context.get("characters", [])
        if (row.get("id") if isinstance(row, dict) else getattr(row, "id", None)) in ids
    ]
    return context


async def attach_project_facts(engine, context):
    """把设定与事实词典注入上下文：写正文时不能改口已登记的数字/时间线/归属。"""
    project_id = (context.get("project") or {}).get("id")
    if not project_id:
        return context
    try:
        context["facts"] = await run_in_threadpool(facts_db.list_active, engine, project_id)
    except Exception:
        logger.warning("事实词典读取失败；本章不注入", exc_info=True)
        context["facts"] = []
    return context


@router.post("/chapters/{chapter_id}/draft", response_model=DraftReceipt, summary="生成并保存章节正文初稿")
async def enforce_chapter_plan_precheck(engine, chapter_id: int) -> None:
    precheck = await run_in_threadpool(chapter_plan_precheck, engine, chapter_id)
    if not precheck["passed"]:
        reasons = "；".join(str(item.get("message") or item.get("rule_id"))
                            for item in precheck["issues"])
        raise HTTPException(409, f"章前正典预检未通过：{reasons}")


async def enforce_reader_gate(chapter_id, project_id, payload, user, engine, receipt, word_range, context):
    """正文生成后的读者门禁：至少 3 位读者综合分 >= 8.0，未通过带反馈重写，最多重试 2 次。"""
    from api import reader_panel_api as reader_panel

    content = (context.get("chapter") or {}).get("content") or ""
    attempts = 0
    gate = report = None
    while True:
        gate, report = await reader_panel.review_chapter_gate(
            chapter_id, project_id, payload, user, engine)
        attempts += 1
        passed = gate.get("passed_count") or 0
        total = len(gate.get("reader_scores") or [])
        emit_generation_event(
            "status",
            message=f"读者评审团：{passed}/{total} 位读者达到 {gate.get('threshold')} 分（第 {attempts} 次）。")
        if gate.get("passed") or attempts > READER_GATE_MAX_RETRIES:
            break
        instruction = reader_panel.reader_gate_feedback(report, gate)
        retry_payload = payload.model_copy(update={"instruction": instruction})
        rewrite_context = await load_context(chapter_context, chapter_id, True, True)
        rewrite_context = await attach_chapter_characters(engine, chapter_id, rewrite_context)
        rewrite_context = await attach_project_facts(engine, rewrite_context)
        if word_range:
            rewrite_context["word_range"] = word_range
        artifact = await generate(agents.DRAFT_REWRITE, rewrite_context, retry_payload)
        content, notes = await fit_chapter_length(rewrite_context, artifact.content, word_range, retry_payload)
        if notes:
            emit_generation_event("status", message="；".join(notes))
        receipt = await run_in_threadpool(
            save_rewritten_draft, engine, chapter_id, content, rewrite_context["chapter"],
            getattr(artifact, "character_updates", ()))
        rewrite_context["chapter"]["content"] = content
        context = rewrite_context
    gate_state = {
        "passed": bool(gate.get("passed")),
        "passed_count": int(gate.get("passed_count") or 0),
        "required_readers": int(gate.get("required_readers") or 3),
        "threshold": gate.get("threshold"),
        "attempts": attempts,
        "reader_scores": gate.get("reader_scores") or [],
        "failed_readers": gate.get("failed_readers") or [],
        "summary": (report or {}).get("summary") or {},
    }
    await run_in_threadpool(merge_chapter_check_state, engine, chapter_id, reader_gate=gate_state)
    return content, context, receipt, gate_state


async def write_draft(chapter_id: RowId, payload: DraftRequest, user: CurrentAccount, engine: Database,
    *, auto_outline=True):
    await run_in_threadpool(require_resource, engine, "novel_chapter", chapter_id, user.id)
    await enforce_chapter_plan_precheck(engine, chapter_id)
    context = await load_context(chapter_context, chapter_id, False)
    if int(context["chapter"].get("chapter_number") or 0) > 1:
        await refresh_chapter_contract_for_draft(
            chapter_id, context["chapter"]["project_id"], payload, engine)
        context["chapter"]["plan"] = await run_in_threadpool(load_chapter_plan, engine, chapter_id)
    else:
        await run_in_threadpool(prefill_chapter_contract, engine,
                                context["chapter"]["project_id"], chapter_id)
        context["chapter"]["plan"] = await run_in_threadpool(load_chapter_plan, engine, chapter_id)
    context = await attach_chapter_characters(engine, chapter_id, context)
    context = await attach_project_facts(engine, context)
    # 先算出本章允许的字数区间：生成时作为目标，生成后再校验并按需修复。
    word_range = await run_in_threadpool(draft_word_range, engine, context["chapter"], payload.target_characters)
    if word_range:
        context = {**context, "word_range": {"min": word_range["min"], "max": word_range["max"]}}
    artifact = await generate(agents.DRAFT, context, payload)
    content, length_notes = await fit_chapter_length(context, artifact.content, word_range, payload)
    if length_notes:
        emit_generation_event("status", message="；".join(length_notes))
    emit_generation_event("status", message="正文生成完成，正在保存正文；人物进展请另行启动分析任务…")
    # Legacy combined artifacts may still be returned by an older caller. New
    # body agents use ChapterContentDraft and never produce these updates.
    receipt = await run_in_threadpool(save_draft, engine, chapter_id, content, context["chapter"],
                                      getattr(artifact, "character_updates", ()), word_range=word_range)
    if getattr(payload, "model", None) and generation_jobs.current_job_id():
        context["chapter"]["content"] = content
        content, context, receipt, gate = await enforce_reader_gate(
            chapter_id, context["chapter"]["project_id"], payload, user, engine,
            receipt, word_range, context)
        if not gate.get("passed"):
            raise HTTPException(
                502,
                f"读者评审团未通过：{gate.get('passed_count')}/{len(gate.get('reader_scores') or [])} 位读者达到 "
                f"{gate.get('threshold')} 分，至少需要 {gate.get('required_readers')} 位；"
                "已保留最后一次生成结果，请根据读者意见重试。")
    if word_range and not word_range["min"] <= visible_length(content) <= word_range["max"]:
        receipt = receipt.model_copy(update={"warning":
            f"正文字数 {visible_length(content)} 不在 {word_range['min']}—{word_range['max']} 区间，"
            "可重写或手动调整篇幅。"})
    receipt = await with_chapter_summary(receipt, chapter_id, payload, user, engine)
    receipt = await with_chapter_self_check(receipt, chapter_id, content, context, payload, user, engine)
    receipt = await with_chapter_discovery(receipt, chapter_id, context, payload, user, engine)
    chapter = context["chapter"]
    if int(chapter.get("chapter_number") or 0) == 1:
        await calibrate_style_baseline(chapter["project_id"], content, payload, user, engine)
    if auto_outline:
        await schedule_auto_consistency(chapter["project_id"], chapter_id, user, engine)
    return receipt


async def schedule_auto_consistency(project_id, chapter_id, user, engine, *, force=False):
    """正文变化达到阈值或批量结束后，自动发起覆盖所属大纲全部已写章节的核对。"""
    from api.novel_consistency_api import auto_consistency_due, start_auto_consistency
    try:
        if not force and not await run_in_threadpool(
                auto_consistency_due, engine, project_id, chapter_id):
            return None
        job = await start_auto_consistency(
            project_id, chapter_id, user, engine, force_full=force)
        if job is not None:
            emit_generation_event("status", message=f"已自动发起一致性核对：{job.title}。")
    except Exception as exc:
        logger.warning("自动一致性核对发起失败：项目=%s，章节=%s，错误=%s",
                       project_id, chapter_id, type(exc).__name__)


async def with_chapter_discovery(receipt, chapter_id, context, payload, user, engine):
    """正文保存后只读本章发现新角色/势力；杂记仍由单章自校验负责。"""
    from api.novel_consistency_api import discover_chapter_entities
    try:
        await discover_chapter_entities(
            context["chapter"]["project_id"], chapter_id, user, engine, model=payload.model)
    except Exception as exc:
        # 实体发现失败不应影响正文交付；完整核对只处理跨章一致性。
        logger.warning("单章实体识别未完成：章节=%s，错误=%s", chapter_id, type(exc).__name__)
        emit_generation_event("status", message="单章实体识别未完成，完整一致性核对仍可手动发起。")
    try:
        result = await run_in_threadpool(
            supplement_plan_cast_characters, engine, context["chapter"]["project_id"],
            chapter_id, context["chapter"].get("chapter_number") or 0)
        if result.get("created") or result.get("resolved"):
            emit_generation_event("status", message=(
                f"已按章节规划补充角色：{result.get('created', 0)} 个新角色，"
                f"回填规划角色 {result.get('resolved', 0)} 个。"))
    except Exception as exc:
        logger.warning("按章节规划补充角色失败：章节=%s，错误=%s", chapter_id, type(exc).__name__)
    return receipt


async def with_chapter_self_check(receipt, chapter_id, content, context, payload, user, engine):
    """正文落库后自校验，并把重要事件/地点/器物/人物变化写入杂记。"""
    project_id = context["chapter"]["project_id"]
    try:
        existing = await run_in_threadpool(misc_db.titles, engine, project_id)
        check_context = {
            "project": context.get("project"),
            "world": context.get("world"),
            "characters": context.get("characters"),
            "character_progress": context.get("character_progress") or [],
            "previous_chapter": context.get("previous_chapter"),
            "outline": context.get("outline"),
            "volume": context.get("volume"),
            "facts": context.get("facts") or [],
            "chapter": {key: value for key, value in context["chapter"].items()
                        if key in ("id", "chapter_number", "title", "summary", "volume_id")},
            "content": str(content or ""),
            "existing_misc": existing[-80:],
        }
        emit_generation_event("status", message="正文已保存，正在自校验并写入杂记…")
        artifact = await generate(agents.CHAPTER_SELF_CHECK, check_context, payload)
        candidates = [item.model_dump() for item in artifact.misc_notes]
        saved = await run_in_threadpool(
            misc_db.save_analysis_candidates, engine, project_id,
            {"id": chapter_id, "volume_id": context["chapter"].get("volume_id")},
            candidates, "volume") if candidates else 0
        notes = [str(item).strip() for item in artifact.consistency_notes if str(item).strip()]
        await run_in_threadpool(merge_chapter_check_state, engine, chapter_id,
                                self_check={"notes": notes})
        warning_parts = []
        if notes:
            warning_parts.append("自校验差异：" + "；".join(notes[:4]))
        if saved:
            warning_parts.append(f"已写入杂记 {saved} 条")
        if warning_parts:
            if isinstance(receipt, dict):
                receipt = {**receipt, "warning": "；".join(filter(None, [receipt.get("warning"), *warning_parts]))}
            else:
                receipt = receipt.model_copy(update={"warning":
                    "；".join(filter(None, [receipt.warning, *warning_parts]))})
    except Exception as exc:  # 自校验失败不能影响正文交付
        emit_generation_event("status", message=f"自校验未完成：{exc}")
        note = f"自校验未完成：{exc}"
        if isinstance(receipt, dict):
            receipt = {**receipt, "warning": "；".join(filter(None, [receipt.get("warning"), note]))}
        else:
            receipt = receipt.model_copy(update={"warning":
                "；".join(filter(None, [receipt.warning, note]))})
    try:
        removed = await run_in_threadpool(
            foreshadow_db.purge_expired_short, engine, project_id,
            context["chapter"].get("chapter_number") or 0)
        if removed:
            note = f"已自动销毁 {removed} 条超期短期伏笔"
            if isinstance(receipt, dict):
                receipt = {**receipt, "warning": "；".join(filter(None, [receipt.get("warning"), note]))}
            else:
                receipt = receipt.model_copy(update={"warning":
                    "；".join(filter(None, [receipt.warning, note]))})
    except Exception:
        logger.warning("短期伏笔超期销毁失败", exc_info=True)
    await maybe_merge_volume_misc(context, payload, user, engine)
    return receipt


def volume_chapters_written(engine, volume_id: int) -> bool:
    chapter = tables["novel_chapter"]
    with engine.begin() as connection:
        rows = connection.execute(select(chapter.c.status, chapter.c.content).where(
            chapter.c.volume_id == volume_id)).mappings().all()
    return bool(rows) and all(row["status"] != "planned" and str(row.get("content") or "").strip()
                              for row in rows)


async def maybe_merge_volume_misc(context, payload, user, engine):
    """卷末：只在整卷章节已有正文时，自动把卷级杂记归并到全局杂记。"""
    try:
        project_id = context["chapter"]["project_id"]
        volume_id = context["chapter"].get("volume_id")
        if not volume_id or not await run_in_threadpool(volume_chapters_written, engine, volume_id):
            return
        if not await run_in_threadpool(misc_db.volume_needs_merge, engine, project_id, volume_id):
            return
        volume_notes = await run_in_threadpool(misc_db.list_volume_notes, engine, project_id, volume_id)
        if not volume_notes:
            return
        global_notes = await run_in_threadpool(misc_db.list_global_notes, engine, project_id)
        merge_context = {
            "project": context.get("project"),
            "volume": context.get("volume"),
            "volume_notes": volume_notes,
            "global_notes": global_notes,
        }
        emit_generation_event("status", message="本卷已完成，正在自动归并全局杂记…")
        artifact = await generate(agents.VOLUME_MISC_MERGE, merge_context, payload)
        result = await run_in_threadpool(
            misc_db.save_volume_merge, engine, project_id, volume_id,
            [item.model_dump() for item in artifact.notes])
        if result["created"] or result["updated"] or result["skipped"]:
            emit_generation_event("status", message=(
                f"全局杂记已更新：新增 {result['created']} 条，更新 {result['updated']} 条"
                + (f"，跳过 {result['skipped']} 条用户编辑" if result["skipped"] else "")))
    except Exception as exc:  # 卷末整理不能影响正文交付
        logger.warning("卷末全局杂记归并未完成：%s", exc)
        emit_generation_event("status", message="卷末全局杂记归并未完成，可稍后手工重试。")


async def with_chapter_summary(receipt, chapter_id, payload, user, engine):
    """正文落库后补一份事后摘要；失败只加提示，不回滚正文。"""
    note = await refresh_chapter_summary(chapter_id, payload, user, engine)
    if not note:
        return receipt
    if isinstance(receipt, dict):
        return receipt
    return receipt.model_copy(update={"warning": "；".join(filter(None, [receipt.warning, note]))})


@router.post("/projects/{project_id}/world/generate", summary="根据项目设定生成或重写世界观")
async def generate_world(project_id: RowId, payload: WorldGenerateRequest,
                         user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    async with novel_session() as session:
        project = await read(session, "project", project_id)
        worlds = await all_context_rows(session, "world", project_id=project_id)
        current = next((row for row in worlds if row.get("is_current")), None)
        context = {
            "project": excerpt(project, "id", "title", "genre", "setting", "tone", "target_length",
                               "target_word_count", "premise", "protagonist_goal", limit=4000),
            "existing_world": excerpt(current, "id", "title", "summary", "era", "history", "rules", "cultures",
                                      "template", limit=6000) if current else None,
            "rewrite": bool(current),
            "instruction": payload.instruction,
        }
    emit_generation_event("status", message="正在根据项目设定整理世界观…")
    artifact = await generate(agents.WORLD_BUILDER, context, payload)
    if project.get("target_word_count"):
        artifact = artifact.model_copy(update={"template": artifact.template.model_copy(update={
            "target_word_count": int(project["target_word_count"])})})
    if not artifact.template.genre:
        artifact = artifact.model_copy(update={"template": artifact.template.model_copy(update={
            "genre": project.get("genre") or "综合"})})
    if not artifact.template.tone:
        artifact = artifact.model_copy(update={"template": artifact.template.model_copy(update={
            "tone": project.get("tone") or ""})})
    result = await run_in_threadpool(save_world_draft, engine, project_id, artifact)
    emit_generation_event("status", message="世界观已保存为当前版本。")
    return result


@router.post("/projects/{project_id}/world/generate/tasks", status_code=202, summary="后台生成或重写世界观")
async def start_generate_world(project_id: RowId, payload: WorldGenerateRequest,
                               user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    title = "重写世界观" if payload.instruction else "生成世界观"

    async def operation():
        return await generate_world(project_id, payload, user, engine)

    job = generation_jobs.store.start(
        account_id=user.id, key=f"world-generate:{project_id}:{uuid4().hex}",
        kind="worldbuilding", title=title, project_id=project_id,
        request={"project_id": project_id, "instruction": payload.instruction, "model": payload.model},
        operation=operation)
    return job.summary()


def validate_batch_chapters(engine, project_id, chapter_ids, account_id):
    """Check and snapshot all chapters before a serial batch starts."""
    require_resource(engine, "novel_project", project_id, account_id)
    chapter = tables["novel_chapter"]
    with transaction(engine) as connection:
        rows = {}
        json_columns = legacy_json_columns(connection, chapter.name)
        for chapter_id in chapter_ids:
            row = response_row(get_row(connection, chapter, chapter_id), json_columns)
            if row["project_id"] != project_id:
                raise HTTPException(404, "所选章节不属于当前小说")
            if row["status"] != "planned" or row["content"].strip():
                raise HTTPException(409, f"第 {row['chapter_number']} 章已有正文或不是待写作状态")
            rows[chapter_id] = row
    return sorted(rows.values(), key=lambda row: (row["chapter_number"], row["id"]))


async def draft_chapter_operation(chapter, payload, user, engine):
    """单章批量写作子任务：生成正文 → 分析人物进展，失败只返回说明。"""
    draft = await write_draft(chapter["id"], DraftRequest(
        target_characters=payload.target_characters, instruction=payload.instruction,
        model=payload.model, thinking=payload.thinking), user, engine, auto_outline=False)
    warning = draft.warning
    progress_count = 0
    try:
        progress = await analyze_character_progress(
            chapter["id"], WritingInput(instruction=payload.instruction, model=payload.model,
                                        thinking=payload.thinking), user, engine)
    except HTTPException as exc:
        # 正文已保存，人物进展失败不应让整章作废。
        warning = "；".join(filter(None, [warning, f"人物进展未保存：{exc.detail}"]))
    else:
        progress_count = progress.updated_count
        if progress.warning:
            warning = "；".join(filter(None, [warning, progress.warning]))
    return {"word_count": draft.word_count, "progress_count": progress_count, "warning": warning}

async def write_batch_drafts(project_id: RowId, payload: BatchDraftRequest,
                             user: CurrentAccount, engine: Database):
    chapters = await run_in_threadpool(validate_batch_chapters, engine, project_id,
                                       payload.chapter_ids, user.id)
    completed, warnings = [], []
    parent_job_id = generation_jobs.current_job_id()
    for index, chapter in enumerate(chapters, 1):
        emit_generation_event("status", message=f"正在生成第 {chapter['chapter_number']} 章（{index}/{len(chapters)}）…")
        # 每章一个独立子任务：批量写作时也能逐章看进度。
        child = generation_jobs.store.start(
            account_id=user.id, key=f"draft-chapter:{chapter['id']}:{uuid4().hex}",
            kind="draft_chapter", title=f"正文 · 第 {chapter['chapter_number']} 章",
            project_id=project_id, resource_id=chapter["id"],
            request={"parent_job_id": parent_job_id, "chapter_number": chapter["chapter_number"]},
            operation=lambda: draft_chapter_operation(chapter, payload, user, engine))
        try:
            data = await generation_jobs.store.wait(child)
        except HTTPException as exc:
            # 单章失败不拖垮整批：记 warning，继续后面的章节。
            warnings.append(f"第 {chapter['chapter_number']} 章：{exc.detail}")
            continue
        if not data:
            warnings.append(f"第 {chapter['chapter_number']} 章：模型没有返回可用正文")
            continue
        if data.get("warning"):
            warnings.append(f"第 {chapter['chapter_number']} 章：{data['warning']}")
        completed.append(BatchDraftChapterReceipt(
            chapter_id=chapter["id"], chapter_number=chapter["chapter_number"], title=chapter["title"],
            word_count=int(data.get("word_count") or 0), progress_count=int(data.get("progress_count") or 0)))

    if not completed:
        reason = warnings[0] if warnings else "模型没有返回可用正文"
        raise HTTPException(502, f"所选 {len(chapters)} 章均未生成成功，未保存任何正文：{reason}")
    emit_generation_event("status", message=f"批量写作完成：成功 {len(completed)}/{len(chapters)} 章。")
    from api.novel_consistency_api import chapter_outline_representatives
    representatives = await run_in_threadpool(
        chapter_outline_representatives, engine, project_id, [row.chapter_id for row in completed])
    for representative in representatives:
        await schedule_auto_consistency(project_id, representative, user, engine, force=True)
    return BatchDraftReceipt(project_id=project_id, completed_count=len(completed), chapters=completed,
                             warning="；".join(warnings), failed_count=len(chapters) - len(completed))


@router.post("/projects/{project_id}/chapters/batch-draft", response_model=BatchDraftReceipt,
             summary="按章节顺序批量生成正文并分析人物进展")
async def write_batch_draft(project_id: RowId, payload: BatchDraftRequest,
                            user: CurrentAccount, engine: Database):
    await run_in_threadpool(validate_batch_chapters, engine, project_id, payload.chapter_ids, user.id)
    return await write_batch_drafts(project_id, payload, user, engine)


@router.post("/projects/{project_id}/outline/suggest", summary="读取上一卷大纲和章节规划，AI 续写新一卷规划")
async def suggest_next_outline(project_id: RowId, payload: OutlineSuggestRequest,
                               user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    outline, volume = tables["novel_outline"], tables["novel_outline_volume"]
    with transaction(engine) as connection:
        project = connection.execute(select(tables["novel_project"]).where(
            tables["novel_project"].c.id == project_id)).mappings().one()
        previous = connection.execute(
            select(volume).join(outline, volume.c.outline_id == outline.c.id).where(
                outline.c.project_id == project_id,
                volume.c.volume_number < payload.volume_number,
            ).order_by(volume.c.volume_number.desc()).limit(1)).mappings().first()
        if previous is None:
            raise HTTPException(409, "还没有上一卷大纲，请先生成上一卷后再使用 AI 帮写")
        beats = connection.execute(select(tables["novel_plot_beat"]).where(
            tables["novel_plot_beat"].c.volume_id == previous["id"]).order_by(
            tables["novel_plot_beat"].c.sort_order)).mappings().all()
        chapters = connection.execute(select(tables["novel_chapter"]).where(
            tables["novel_chapter"].c.volume_id == previous["id"]).order_by(
            tables["novel_chapter"].c.chapter_number)).mappings().all()
        foreshadows = connection.execute(select(foreshadow_db.foreshadow).where(
            foreshadow_db.foreshadow.c.project_id == project_id,
            foreshadow_db.foreshadow.c.status.notin_(("abandoned",))).order_by(
            foreshadow_db.foreshadow.c.id)).mappings().all()
        characters = connection.execute(select(tables["novel_character"]).where(
            tables["novel_character"].c.project_id == project_id).order_by(
            tables["novel_character"].c.id)).mappings().all()
    context = {
        "project": {key: project.get(key) for key in ("id", "title", "genre", "setting", "tone", "target_word_count", "premise", "protagonist_goal")},
        "previous_volume": {key: previous.get(key) for key in (
            "id", "volume_number", "title", "summary", "protagonist_goal", "main_conflict", "climax",
            "ending_hook", "plot_progression", "target_word_min", "target_word_max")},
        "previous_plot_beats": [{"title": row["title"], "summary": row["summary"], "foreshadowing": row["foreshadowing"]}
                                 for row in beats],
        "previous_chapter_plan": [{"chapter_number": row["chapter_number"], "title": row["title"],
                                    "summary": row["summary"][:1200], "status": row["status"]}
                                   for row in chapters],
        "foreshadows": [{"id": row["id"], "title": row["title"], "status": row["status"],
                          "summary": row["summary"], "details": row["details"][:1200]} for row in foreshadows],
        "characters": [{"id": row["id"], "name": row["name"], "role": row["role"],
                         "summary": row["summary"]} for row in characters],
        "requested_volume": payload.model_dump(mode="json"),
    }
    return await generate(agents.OUTLINE_SUGGESTER, context, payload)


@router.post("/outlines/{outline_id}/rewrite", response_model=OutlineReceipt, status_code=201, summary="重写大纲并保存为新版本")
async def rewrite_outline(outline_id: RowId, payload: OutlineRequest, user: CurrentAccount, engine: Database):
    project_id = await run_in_threadpool(task_project, engine, "novel_outline", outline_id, user.id)
    volume_number = payload.volume_number or await run_in_threadpool(outline_volume_number, engine, outline_id)
    context, sources = await load_context(character_context, project_id, outline_id)
    budget = resolved_volume_budget(payload, context.get("project") or {}, volume_number)
    payload = apply_volume_budget(payload, budget)
    context["volume_plan"] = {"volume_number": volume_number,
                              "theme": payload.volume_theme.strip() or payload.instruction.strip()}
    if budget:
        context["volume_plan"].update({
            "volume_count": budget["volume_count"],
            "word_budget": budget["budget"],
            "chapter_estimate": f"{budget['chapter_min']}—{budget['chapter_max']} 章",
        })
        emit_generation_event(
            "status",
            message=f"本卷第 {volume_number} 卷预算 {budget['budget']:,} 字"
                    f"（全书 {int(payload.total_word_count or (context.get('project') or {}).get('target_word_count') or 0):,} 字，"
                    f"比例 {payload.volume_ratio or (context.get('project') or {}).get('volume_ratio') or '等分'}）。")
    context["outline_plan"] = {
        "target_word_min": payload.target_word_min,
        "target_word_max": payload.target_word_max,
        "plot_progression": payload.plot_progression,
    }
    if payload.brief:
        context["plan_brief"] = payload.brief
        if not payload.plot_progression:
            context["outline_plan"]["plot_progression"] = brief_plot_progression(payload.brief)
    artifact, brief_check = await generate_outline_with_brief(agents.OUTLINE_REWRITE, payload, context)
    if len(artifact.volumes) != 1:
        raise HTTPException(502, "每次只重写一卷大纲，模型返回了多个分卷，重写结果未保存")
    if (isinstance(payload.brief, dict) and payload.brief.get("strict")
            and brief_check and brief_check.get("failed")):
        raise HTTPException(502, "大纲未通过规划简报的严格校验："
                                 f"{brief_violation_hint(brief_check)}；结果未保存")
    # 伏笔不再在大纲阶段规划，统一由章节规划写入伏笔表。
    artifact = artifact.model_copy(update={"volumes": [
        volume.model_copy(update={"foreshadows": []}) for volume in artifact.volumes]})
    emit_generation_event("status", message="单卷大纲校验通过，正在保存新版…")
    settings = payload.model_dump(include={"target_word_min", "target_word_max", "plot_progression"})
    settings["plan_brief"] = payload.brief
    settings["volume_ratio"] = payload.volume_ratio or str((context.get("project") or {}).get("volume_ratio") or "")
    settings["total_word_count"] = int(payload.total_word_count or 0)
    if budget:
        settings["volume_budgets"] = {volume_number: (budget["min"], budget["max"])}
    receipt = await run_in_threadpool(save_outline, engine, project_id, artifact, sources, volume_number, settings)
    if brief_check is not None:
        if receipt.volume_ids:
            await run_in_threadpool(update_plan_brief, engine, receipt.volume_ids[0], brief_check=brief_check)
        receipt = receipt.model_copy(update={"brief_check": brief_check})
    return receipt


@router.post("/chapters/{chapter_id}/rewrite", response_model=DraftReceipt, summary="重写章节正文并保存为草稿")
async def rewrite_draft(chapter_id: RowId, payload: DraftRequest, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_chapter", chapter_id, user.id)
    await enforce_chapter_plan_precheck(engine, chapter_id)
    context = await load_context(chapter_context, chapter_id, False, True)
    if int(context["chapter"].get("chapter_number") or 0) > 1:
        await refresh_chapter_contract_for_draft(
            chapter_id, context["chapter"]["project_id"], payload, engine)
        context["chapter"]["plan"] = await run_in_threadpool(load_chapter_plan, engine, chapter_id)
    context = await attach_chapter_characters(engine, chapter_id, context)
    context = await attach_project_facts(engine, context)
    artifact = await generate(agents.DRAFT_REWRITE, context, payload)
    emit_generation_event("status", message="重写正文生成完成，正在替换正文；人物进展请另行启动分析任务…")
    receipt = await run_in_threadpool(save_rewritten_draft, engine, chapter_id, artifact.content,
                                      context["chapter"], getattr(artifact, "character_updates", ()))
    receipt = await with_chapter_summary(receipt, chapter_id, payload, user, engine)
    receipt = await with_chapter_self_check(receipt, chapter_id, artifact.content, context, payload, user, engine)
    receipt = await with_chapter_discovery(receipt, chapter_id, context, payload, user, engine)
    await schedule_auto_consistency(context["chapter"]["project_id"], chapter_id, user, engine)
    return receipt


@router.post("/chapters/{chapter_id}/polish", response_model=DraftReceipt, summary="润色章节正文并保存为草稿")
async def polish_chapter(chapter_id: RowId, payload: DraftRequest, user: CurrentAccount, engine: Database):
    return await polish_draft(chapter_id, payload, user, engine)


@router.post("/chapters/{chapter_id}/continue", response_model=DraftReceipt, summary="续写章节并追加到原正文")
async def continue_chapter(chapter_id: RowId, payload: DraftRequest, user: CurrentAccount, engine: Database):
    return await continue_draft(chapter_id, payload, user, engine)


async def polish_draft(chapter_id: RowId, payload: DraftRequest, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_chapter", chapter_id, user.id)
    await enforce_chapter_plan_precheck(engine, chapter_id)
    context = await load_context(chapter_context, chapter_id, False, True)
    if int(context["chapter"].get("chapter_number") or 0) > 1:
        await refresh_chapter_contract_for_draft(
            chapter_id, context["chapter"]["project_id"], payload, engine)
        context["chapter"]["plan"] = await run_in_threadpool(load_chapter_plan, engine, chapter_id)
    context = await attach_chapter_characters(engine, chapter_id, context)
    context = await attach_project_facts(engine, context)
    artifact = await generate(agents.DRAFT_POLISH, context, payload)
    emit_generation_event("status", message="正文润色完成，正在核对原文并保存…")
    receipt = await run_in_threadpool(save_rewritten_draft, engine, chapter_id, artifact.content,
                                      context["chapter"], getattr(artifact, "character_updates", ()))
    receipt = await with_chapter_summary(receipt, chapter_id, payload, user, engine)
    receipt = await with_chapter_self_check(receipt, chapter_id, artifact.content, context, payload, user, engine)
    receipt = await with_chapter_discovery(receipt, chapter_id, context, payload, user, engine)
    await schedule_auto_consistency(context["chapter"]["project_id"], chapter_id, user, engine)
    return receipt


async def continue_draft(chapter_id: RowId, payload: DraftRequest, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_chapter", chapter_id, user.id)
    await enforce_chapter_plan_precheck(engine, chapter_id)
    context = await load_context(chapter_context, chapter_id, False, True)
    if int(context["chapter"].get("chapter_number") or 0) > 1:
        await refresh_chapter_contract_for_draft(
            chapter_id, context["chapter"]["project_id"], payload, engine)
        context["chapter"]["plan"] = await run_in_threadpool(load_chapter_plan, engine, chapter_id)
    context = await attach_chapter_characters(engine, chapter_id, context)
    context = await attach_project_facts(engine, context)
    artifact = await generate(agents.DRAFT_CONTINUE, context, payload)
    emit_generation_event("status", message="续写完成，正在核对章节原文并追加保存…")
    receipt = await run_in_threadpool(save_continued_draft, engine, chapter_id, artifact.content,
                                      context["chapter"])
    receipt = await with_chapter_summary(receipt, chapter_id, payload, user, engine)
    original_content = context["chapter"].get("content") or ""
    separator = "" if original_content.endswith(("\n", "\r", " ", "\t")) else "\n\n"
    saved_content = original_content + separator + artifact.content.strip()
    receipt = await with_chapter_self_check(receipt, chapter_id, saved_content, context, payload, user, engine)
    receipt = await with_chapter_discovery(receipt, chapter_id, context, payload, user, engine)
    await schedule_auto_consistency(context["chapter"]["project_id"], chapter_id, user, engine)
    return receipt


@router.post("/chapters/{chapter_id}/character-progress", response_model=CharacterProgressReceipt,
             summary="分析已保存章节中的人物正文进展")
async def analyze_character_progress(chapter_id: RowId, payload: WritingInput, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_chapter", chapter_id, user.id)
    context = await load_context(character_progress_context, chapter_id)
    artifact = await generate(agents.CHARACTER_PROGRESS, context, payload)
    emit_generation_event("status", message="人物进展分析完成，正在校验原文依据并保存…")
    return await run_in_threadpool(save_character_progress, engine, chapter_id, context["chapter"],
                                   artifact.character_updates)


@router.post("/outlines/{outline_id}/rewrite/stream", summary="实时重写大纲")
async def stream_rewrite_outline(outline_id: RowId, payload: OutlineRequest, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_outline", outline_id, user.id)
    return generation_response(lambda: rewrite_outline(outline_id, payload, user, engine))


@router.post("/chapters/{chapter_id}/rewrite/stream", summary="实时重写正文")
async def stream_rewrite_draft(chapter_id: RowId, payload: DraftRequest, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_chapter", chapter_id, user.id)
    return generation_response(lambda: rewrite_draft(chapter_id, payload, user, engine))


@router.post("/chapters/{chapter_id}/polish/stream", summary="实时润色章节正文")
async def stream_polish_draft(chapter_id: RowId, payload: DraftRequest, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_chapter", chapter_id, user.id)
    return generation_response(lambda: polish_draft(chapter_id, payload, user, engine))


@router.post("/chapters/{chapter_id}/continue/stream", summary="实时续写章节正文并追加保存")
async def stream_continue_draft(chapter_id: RowId, payload: DraftRequest, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_chapter", chapter_id, user.id)
    return generation_response(lambda: continue_draft(chapter_id, payload, user, engine))


@router.post("/chapters/{chapter_id}/review", response_model=ReviewReceipt, summary="审读章节正文并返回修改建议")
async def review_chapter(chapter_id: RowId, payload: WritingInput, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_chapter", chapter_id, user.id)
    context = await load_context(chapter_context, chapter_id, True)
    report = await generate(agents.REVIEW, context, payload)
    # 自评总分低于 60 时，即使模型给了 ready 也按「建议修改」处理，避免低分稿件直接通过。
    if report.scores and report.scores.total < 60 and report.verdict == "ready":
        report = report.model_copy(update={
            "verdict": "revise",
            "summary": f"自评总分 {report.scores.total}/80，低于 60 分，建议大改后再交付。{report.summary}"})
    # 模型意见之外，再补一层确定性检查（引号/字数/章末钩子），结论可复现。
    stored_state = await run_in_threadpool(load_chapter_check_state, engine, chapter_id)
    stored_range = stored_state.get("word_range") if isinstance(stored_state, dict) else None
    word_range = await run_in_threadpool(chapter_word_range, engine, context["chapter"])
    if not word_range and isinstance(stored_range, dict) and stored_range.get("min") and stored_range.get("max"):
        word_range = {"min": int(stored_range["min"]), "max": int(stored_range["max"])}
    checks = chapter_checks(context["chapter"].get("content") or "",
                            word_count=visible_length(context["chapter"].get("content")),
                            word_range=word_range)
    receipt = ReviewReceipt(**report.model_dump(), checks=checks)
    await run_in_threadpool(merge_chapter_check_state, engine, chapter_id,
                            review={"report": receipt.model_dump(mode="json")})
    return receipt


def load_health_chapters(engine, project_id):
    chapter = tables["novel_chapter"]
    with engine.connect() as connection:
        rows = connection.execute(select(
            chapter.c.id, chapter.c.project_id, chapter.c.volume_id, chapter.c.chapter_number, chapter.c.title,
            chapter.c.summary, chapter.c.content,
            chapter.c.word_count, chapter.c.actual_summary, chapter.c.status, chapter.c.fact_conflicts,
            chapter.c.opening_type, chapter.c.hook_type, chapter.c.check_state,
        ).where(chapter.c.project_id == project_id).order_by(chapter.c.chapter_number)).mappings().all()
    chapters = []
    for row in rows:
        item = dict(row)
        for key in ("fact_conflicts", "check_state"):
            if isinstance(item.get(key), str):
                try:
                    item[key] = json.loads(item[key])
                except (TypeError, ValueError):
                    pass
        chapters.append(item)
    return chapters


def attach_health_word_ranges(engine, chapters):
    """体检使用的每章有效区间：当前分卷预算优先，否则用生成时保存的目标区间。"""
    cache = {}
    for row in chapters:
        state = row.get("check_state") if isinstance(row.get("check_state"), dict) else {}
        stored = state.get("word_range") if isinstance(state, dict) else None
        volume_id = row.get("volume_id")
        budget = None
        if volume_id is not None:
            if volume_id not in cache:
                cache[volume_id] = chapter_word_range(engine, {"volume_id": volume_id})
            budget = cache[volume_id]
        if budget:
            row["word_range"] = {"min": int(budget["min"]), "max": int(budget["max"])}
        elif isinstance(stored, dict) and stored.get("min") and stored.get("max"):
            row["word_range"] = {"min": int(stored["min"]), "max": int(stored["max"])}
    return chapters


def load_health_characters(engine, project_id):
    character = tables["novel_character"]
    with engine.connect() as connection:
        rows = connection.execute(select(character.c.id, character.c.name, character.c.role,
                                         character.c.speech_style)
                                  .where(character.c.project_id == project_id)
                                  .order_by(character.c.id)).mappings().all()
    aliases = alias_db.aliases_by_character(engine, project_id)
    return [{**dict(row), "aliases": aliases.get(int(row["id"]), [])} for row in rows]


def project_chapter_minimum(engine, project_id):
    """全书单章字数下限：各分卷按预算折算后取最小，没设预算的分卷不计。"""
    chapter, volume = tables["novel_chapter"], tables["novel_outline_volume"]
    with engine.connect() as connection:
        rows = connection.execute(select(
            volume.c.target_word_min, func.count(chapter.c.id).label("chapters"),
        ).select_from(volume).join(chapter, chapter.c.volume_id == volume.c.id)
            .where(chapter.c.project_id == project_id)
            .group_by(volume.c.id, volume.c.target_word_min)).mappings().all()
    limits = [ceil(int(row["target_word_min"]) / int(row["chapters"]))
              for row in rows if row["target_word_min"] and row["chapters"]]
    return min(limits) if limits else None


async def compute_health(engine, project_id):
    chapters = await run_in_threadpool(load_health_chapters, engine, project_id)
    chapters = await run_in_threadpool(attach_health_word_ranges, engine, chapters)
    characters = await run_in_threadpool(load_health_characters, engine, project_id)
    minimum = min((int(row["word_range"]["min"]) for row in chapters
                   if isinstance(row.get("word_range"), dict) and row["word_range"].get("min")), default=None)
    if minimum is None:
        minimum = await run_in_threadpool(project_chapter_minimum, engine, project_id)
    # 书级核对优先；旧项目还没有书级结果时退回最近一次章节/卷级一致性任务。
    latest_book = await run_in_threadpool(job_db.latest_book_result, engine, project_id)
    latest = latest_book or await run_in_threadpool(job_db.latest_result, engine, project_id, "consistency")
    issue_statuses = await run_in_threadpool(consistency_issue_db.status_map, engine, project_id)
    consistency = None
    if latest and isinstance(latest.get("result"), dict):
        checked_at = latest["checked_at"]
        # 存快照/导出时会把整份报告 json.dumps，时间先转成字符串。
        if hasattr(checked_at, "isoformat"):
            checked_at = checked_at.isoformat()
        issues = [issue for issue in (latest["result"].get("issues") or [])
                  if issue_statuses.get(consistency_issue_db.issue_fingerprint(issue))
                  not in {"resolved", "waived"}]
        consistency = {"checked_at": checked_at, "issues": issues,
                       "scope": "book" if latest_book else "chapter",
                       "job_id": (latest_book or {}).get("job_id") or latest["result"].get("job_id")}
        if latest_book:
            from api.novel_consistency_api import book_coverage_snapshot
            consistency["coverage"] = book_coverage_snapshot(chapters, latest_book["result"])
        consistency["issue_count"] = len(issues)
        consistency["major_count"] = sum(1 for issue in issues if issue.get("severity") == "major")
    canon = await run_in_threadpool(canon_health, engine, project_id)
    return build_health_report(chapters, characters, minimum, consistency, canon)


@router.get("/projects/{project_id}/health", summary="全书确定性体检（不调用模型）")
async def project_health(project_id: RowId, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    await generation_jobs.store.flush()
    return await compute_health(engine, project_id)


@router.post("/projects/{project_id}/health/snapshots", status_code=201,
             summary="保存一次体检快照并与上次对比")
async def save_health_snapshot(project_id: RowId, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    report = await compute_health(engine, project_id)
    previous = await run_in_threadpool(health_reports.latest_snapshot, engine, project_id)
    snapshot_id = await run_in_threadpool(health_reports.save_snapshot, engine, project_id, user.id, report)
    diff = health_reports.diff_reports((previous or {}).get("report"), report)
    emit_generation_event("status", message=f"体检快照已保存（#{snapshot_id}）。")
    return {"snapshot_id": snapshot_id, "report": report,
            "previous": {"id": previous["id"], "created_at": previous["created_at"]} if previous else None,
            "diff": diff}


@router.get("/projects/{project_id}/health/snapshots", summary="体检快照历史")
async def list_health_snapshots(project_id: RowId, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    return {"items": await run_in_threadpool(health_reports.list_snapshots, engine, project_id)}


@router.get("/projects/{project_id}/health/export", summary="导出体检报告（Markdown / JSON）")
async def export_health_report(project_id: RowId, user: CurrentAccount, engine: Database,
                               format: str = "md", snapshot_id: int | None = None):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    if snapshot_id:
        snapshot = await run_in_threadpool(health_reports.get_snapshot, engine, project_id, snapshot_id)
        if snapshot is None:
            raise HTTPException(404, "体检快照不存在，请刷新历史列表")
    else:
        snapshot = await run_in_threadpool(health_reports.latest_snapshot, engine, project_id)
    if snapshot:
        report, created_at = snapshot["report"], snapshot["created_at"] or ""
    else:
        report, created_at = await compute_health(engine, project_id), ""
    title = "未命名作品"
    with transaction(engine) as connection:
        title = connection.execute(select(tables["novel_project"].c.title).where(
            tables["novel_project"].c.id == project_id)).scalar() or title
    if format == "json":
        body = json.dumps(report, ensure_ascii=False, indent=2, default=str)
        media, suffix = "application/json; charset=utf-8", "json"
    else:
        body = health_reports.render_markdown(report, title, created_at)
        media, suffix = "text/markdown; charset=utf-8", "md"
    filename = f"{title}-体检报告-{(created_at or 'latest')[:10]}.{suffix}"
    return Response(content=body, media_type=media, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})


async def style_baseline_context(session, project_id):
    """文风基准的输入：项目定位 + 当前世界观（可选）+ 用户补充要求。"""
    project = await read(session, "project", project_id)
    worlds = await listing(session, "world", project_id=project_id, is_current=True, limit=1)
    context = {
        "project": excerpt(project, "id", "title", "genre", "setting", "tone", "target_length",
                           "premise", "protagonist_goal", limit=1200),
        "world": excerpt(worlds[0], "id", "title", "summary", "era", "rules", limit=1600) if worlds else None,
    }
    return context


def style_baseline_payload(artifact) -> dict:
    return {
        "fingerprint": artifact.fingerprint.strip(),
        "samples": [artifact.opening_sample.strip(), artifact.tension_sample.strip()],
        "negative_list": [item.strip() for item in artifact.negative_list if item.strip()],
        "calibration": [],
    }


async def generate_style_baseline(project_id, payload, user, engine):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    async with novel_session() as session:
        context = await style_baseline_context(session, project_id)
    artifact = await generate(agents.STYLE_BASELINE, context, payload)
    baseline = style_baseline_payload(artifact)
    await run_in_threadpool(save_style_baseline, engine, project_id, baseline)
    emit_generation_event("status", message="全书文风基准已保存，后续正文会按它对齐语感。")
    return baseline


async def calibrate_style_baseline(project_id, content, payload, user, engine):
    """第 1 章定稿后，从正文摘 1—2 段作为校准段落；失败只记日志，不影响正文。"""
    try:
        async with novel_session() as session:
            project = await read(session, "project", project_id)
        baseline = project.get("style_baseline")
        if not isinstance(baseline, dict) or baseline.get("calibration"):
            return
        if not (content or "").strip():
            return
        artifact = await generate(agents.STYLE_CALIBRATION,
                                  {"content": content[:20000]}, payload)
        paragraphs = [item.strip()[:1200] for item in artifact.paragraphs if item.strip()]
        if not paragraphs:
            return
        await run_in_threadpool(save_style_baseline, engine, project_id,
                                {**baseline, "calibration": paragraphs[:2]})
        emit_generation_event("status", message="已用第 1 章正文回填文风校准段落。")
    except Exception as exc:  # 校准失败不影响正文
        logger.warning("文风校准回填失败：项目=%s，错误=%s", project_id, exc)


@router.post("/projects/{project_id}/style-baseline", summary="生成全书文风基准")
async def generate_project_style_baseline(project_id: RowId, payload: WritingInput,
                                          user: CurrentAccount, engine: Database):
    return await generate_style_baseline(project_id, payload, user, engine)


@router.post("/projects/{project_id}/style-baseline/tasks", status_code=202, summary="后台生成全书文风基准")
async def start_style_baseline(project_id: RowId, payload: WritingInput, user: CurrentAccount,
                               engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    return generation_jobs.store.start(
        account_id=user.id, key=f"style-baseline:{project_id}", kind="style_baseline",
        title="生成全书文风基准", project_id=project_id, resource_id=project_id,
        request={"project_id": project_id, "model": payload.model},
        operation=lambda: generate_style_baseline(project_id, payload, user, engine)).summary()


async def chapter_summary_context(session, chapter_id):
    """事后摘要的输入：本章正文 + 计划摘要 + 出场角色 + 已登记事实（用于查矛盾）。"""
    chapter = await read(session, "chapter", chapter_id)
    content = (chapter.get("content") or "").strip()
    if not content:
        raise HTTPException(409, "本章还没有正文，无法生成事后摘要")
    project = await read(session, "project", chapter["project_id"])
    characters = await all_context_rows(session, "character", project_id=chapter["project_id"])
    return {
        "project": excerpt(project, "id", "title", "genre", "tone", "premise"),
        "chapter": excerpt(chapter, "id", "chapter_number", "title", "summary"),
        "content": content[:30000],
        "characters": [excerpt(item, "id", "name", "role", "personality", "goal", "weakness", limit=400)
                       for item in characters[:20]],
        "facts": await facts_context(project["id"]),
    }


async def facts_context(project_id):
    """读已登记事实；读不到时返回空数组，不让摘要任务失败。"""
    try:
        async with novel_session() as session:
            page = await call_novel_tool(session, "list_novel_fact", {"filters": {"project_id": project_id,
                                                                                "limit": 80}})
        return [{"name": row.get("name"), "category": row.get("category"), "value": row.get("value"),
                 "first_chapter": row.get("first_chapter")} for row in page["items"]]
    except Exception:
        logger.warning("事实词典读取失败；本章不做事实矛盾检查", exc_info=True)
        return []


async def refresh_chapter_summary(chapter_id, payload, user, engine) -> str:
    """正文落库后生成事后摘要；失败只返回提示，不影响正文保存。"""
    try:
        async with novel_session() as session:
            context = await chapter_summary_context(session, chapter_id)
        artifact = await generate(agents.CHAPTER_SUMMARY, context, payload)
        await run_in_threadpool(save_chapter_summary, engine, chapter_id, artifact.summary)
        conflicts = [item.model_dump() for item in artifact.fact_conflicts]
        await run_in_threadpool(save_chapter_conflicts, engine, chapter_id, conflicts)
        if conflicts:
            detail = "；".join(f"{item['name']}（登记：{item['fact_value']}）{item['conflict']}"
                              for item in conflicts[:3])
            emit_generation_event("status", message=f"本章与事实词典有 {len(conflicts)} 处矛盾，已记录到章节。")
        try:
            saved = await run_in_threadpool(facts_db.save_facts, engine, context["project"]["id"],
                                            int(context["chapter"]["chapter_number"]), artifact.facts)
        except Exception as exc:  # 词典登记失败不影响正文与摘要
            logger.warning("事实词典登记失败：章节=%s，错误=%s", chapter_id, exc)
        else:
            if saved:
                emit_generation_event("status", message=f"已把本章 {saved} 条硬事实登记进设定与事实词典。")
    except HTTPException as exc:
        return f"事后摘要未生成（{exc.detail}），下一章会沿用章节计划摘要。"
    except Exception as exc:  # 摘要失败不能影响正文
        logger.warning("事后摘要生成失败：章节=%s，错误=%s", chapter_id, exc)
        return "事后摘要未生成，下一章会沿用章节计划摘要。"
    emit_generation_event("status", message="本章事后摘要已保存，下一章会据此承接。")
    if conflicts:
        return f"本章与事实词典有 {len(conflicts)} 处矛盾：{detail}"
    return ""


@router.post("/chapters/{chapter_id}/summary", summary="只读预览本章事后摘要")
async def preview_chapter_summary(chapter_id: RowId, payload: WritingInput, user: CurrentAccount,
                                  engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_chapter", chapter_id, user.id)
    async with novel_session() as session:
        context = await chapter_summary_context(session, chapter_id)
    return await generate(agents.CHAPTER_SUMMARY, context, payload)


@router.post("/chapters/{chapter_id}/summary/tasks", status_code=202, summary="后台生成并保存章节事后摘要")
async def start_chapter_summary(chapter_id: RowId, payload: WritingInput, user: CurrentAccount,
                                engine: Database):
    project_id = await run_in_threadpool(task_project, engine, "novel_chapter", chapter_id, user.id)
    return generation_jobs.store.start(
        account_id=user.id, key=f"chapter-summary:{chapter_id}", kind="chapter_summary",
        title="生成章节事后摘要", project_id=project_id, resource_id=chapter_id,
        request={"chapter_id": chapter_id, "model": payload.model},
        operation=lambda: _save_chapter_summary_job(chapter_id, payload, user, engine)).summary()


async def _save_chapter_summary_job(chapter_id, payload, user, engine):
    warning = await refresh_chapter_summary(chapter_id, payload, user, engine)
    if warning:
        raise HTTPException(502, warning)
    return {"chapter_id": chapter_id, "saved": True}


async def chapter_conformance_context(session, chapter_id, contract):
    chapter = await read(session, "chapter", chapter_id)
    content = chapter.get("content") or ""
    if not content.strip():
        raise HTTPException(409, "该章节还没有可核对的正文")
    if len(content) > 30000:
        raise HTTPException(422, "正文超过单章符合度核对上限 30000 字符")
    return {
        "project": contract.get("project"),
        "chapter": {"id": chapter["id"], "chapter_number": chapter["chapter_number"],
                    "title": chapter["title"], "summary": chapter["summary"], "content": content},
        "contract": contract,
        "volume": contract.get("volume"),
        "cast": contract.get("cast") or [],
        "foreshadows": contract.get("foreshadows") or [],
        "previous_chapter": contract.get("previous_chapter"),
        "limitations": contract.get("limitations") or [],
    }


def validate_conformance(report, content):
    valid, dropped = [], 0
    normalized = "".join(content.split())
    for issue in report.issues:
        quote = "".join((issue.evidence or "").split())
        if not quote or quote not in normalized:
            dropped += 1
            continue
        valid.append(issue)
    limitations = list(report.limitations)
    if dropped:
        limitations.append(f"另有 {dropped} 条问题未能在本章正文中逐字核对，已忽略。")
    verdict = report.verdict
    if verdict == "aligned" and valid:
        verdict = "partial"
        limitations.append("报告声称符合，但给出了可核对的问题，已按问题判定为部分符合。")
    if verdict == "off_track" and not valid:
        verdict = "partial"
        limitations.append("报告声称偏离，但问题依据无法核对，未能确认偏离。")
    return report.model_copy(update={"verdict": verdict, "issues": valid, "limitations": limitations})


@router.get("/chapters/{chapter_id}/contract", summary="读取由章节计划推导的章节契约")
async def chapter_contract(chapter_id: RowId, user: CurrentAccount, engine: Database):
    project_id = await run_in_threadpool(task_project, engine, "novel_chapter", chapter_id, user.id)
    return await run_in_threadpool(build_chapter_contract, engine, project_id, chapter_id)


@router.post("/chapters/{chapter_id}/conformance", response_model=ChapterConformanceReport,
             summary="核对本章正文是否符合章节契约")
async def check_chapter_conformance(chapter_id: RowId, payload: WritingInput, user: CurrentAccount, engine: Database):
    project_id = await run_in_threadpool(task_project, engine, "novel_chapter", chapter_id, user.id)
    contract = await run_in_threadpool(build_chapter_contract, engine, project_id, chapter_id)
    async with novel_session() as session:
        context = await chapter_conformance_context(session, chapter_id, contract)
    report = await generate(agents.CHAPTER_CONFORMANCE, context, payload)
    report = validate_conformance(report, context["chapter"]["content"])
    await run_in_threadpool(merge_chapter_check_state, engine, chapter_id,
                            conformance={"report": report.model_dump(mode="json")})
    return report


@router.post("/chapters/{chapter_id}/conformance/tasks", status_code=202,
             summary="后台核对本章正文是否符合章节契约")
async def start_chapter_conformance(chapter_id: RowId, payload: WritingInput, user: CurrentAccount, engine: Database):
    project_id = await run_in_threadpool(task_project, engine, "novel_chapter", chapter_id, user.id)
    return generation_jobs.store.start(
        account_id=user.id, key=f"chapter-conformance:{chapter_id}:{payload.instruction or ''}",
        kind="chapter_conformance", title="章节符合度核对", project_id=project_id, resource_id=chapter_id,
        operation=lambda: check_chapter_conformance(chapter_id, payload, user, engine)).summary()


@router.post("/projects/{project_id}/outline/stream", summary="实时生成并保存小说大纲")
async def stream_outline(project_id: RowId, payload: OutlineRequest, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    return generation_response(lambda: write_outline(project_id, payload, user, engine))


@router.post("/volumes/{volume_id}/chapter-plan/stream", summary="实时生成并保存章节规划")
async def stream_chapter_plan(volume_id: RowId, payload: ChapterPlanRequest, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_outline_volume", volume_id, user.id)
    return generation_response(lambda: write_chapter_plan(volume_id, payload, user, engine))


@router.post("/chapters/{chapter_id}/draft/stream", summary="实时生成并保存章节正文")
async def stream_draft(chapter_id: RowId, payload: DraftRequest, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_chapter", chapter_id, user.id)
    return generation_response(lambda: write_draft(chapter_id, payload, user, engine))


@router.post("/projects/{project_id}/chapters/batch-draft/stream", summary="实时批量生成章节正文")
async def stream_batch_draft(project_id: RowId, payload: BatchDraftRequest,
                             user: CurrentAccount, engine: Database):
    await run_in_threadpool(validate_batch_chapters, engine, project_id, payload.chapter_ids, user.id)
    return generation_response(lambda: write_batch_drafts(project_id, payload, user, engine))


@router.post("/chapters/{chapter_id}/review/stream", summary="实时审读章节正文")
async def stream_review(chapter_id: RowId, payload: WritingInput, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_chapter", chapter_id, user.id)
    return generation_response(lambda: review_chapter(chapter_id, payload, user, engine))


@router.post("/chapters/{chapter_id}/character-progress/stream", summary="实时分析章节人物正文进展")
async def stream_character_progress(chapter_id: RowId, payload: WritingInput, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_chapter", chapter_id, user.id)
    return generation_response(lambda: analyze_character_progress(chapter_id, payload, user, engine))


def task_project(engine, table_name, record_id, account_id):
    require_resource(engine, table_name, record_id, account_id)
    relation = tables[table_name]
    with transaction(engine) as connection:
        if table_name == "novel_project":
            return record_id
        if table_name == "novel_outline_volume":
            outline = tables["novel_outline"]
            return connection.scalar(select(outline.c.project_id).select_from(
                relation.join(outline, relation.c.outline_id == outline.c.id)).where(relation.c.id == record_id))
        return connection.scalar(select(relation.c.project_id).where(relation.c.id == record_id))


@router.post("/projects/{project_id}/outline/tasks", status_code=202, summary="后台生成大纲")
async def start_outline(project_id: RowId, payload: OutlineRequest, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    return generation_jobs.store.start(account_id=user.id, key=f"outline:{project_id}", kind="outline",
        title="生成单卷大纲", project_id=project_id, resource_id=project_id,
        operation=lambda: write_outline(project_id, payload, user, engine)).summary()


@router.post("/volumes/{volume_id}/chapter-plan/tasks", status_code=202, summary="后台规划章节")
async def start_plan(volume_id: RowId, payload: ChapterPlanRequest, user: CurrentAccount, engine: Database):
    project_id = await run_in_threadpool(task_project, engine, "novel_outline_volume", volume_id, user.id)
    return generation_jobs.store.start(account_id=user.id, key=f"plan:{volume_id}", kind="plan",
        title="生成章节规划", project_id=project_id, resource_id=volume_id,
        operation=lambda: write_chapter_plan(volume_id, payload, user, engine)).summary()


@router.post("/chapters/{chapter_id}/draft/tasks", status_code=202, summary="后台生成正文")
async def start_draft(chapter_id: RowId, payload: DraftRequest, user: CurrentAccount, engine: Database):
    project_id = await run_in_threadpool(task_project, engine, "novel_chapter", chapter_id, user.id)
    return generation_jobs.store.start(account_id=user.id, key=f"draft:{chapter_id}", kind="draft",
        title="生成章节正文", project_id=project_id, resource_id=chapter_id,
        operation=lambda: write_draft(chapter_id, payload, user, engine)).summary()


@router.post("/projects/{project_id}/chapters/batch-draft/tasks", status_code=202,
             summary="后台按顺序批量生成章节正文并分析人物进展")
async def start_batch_draft(project_id: RowId, payload: BatchDraftRequest,
                            user: CurrentAccount, engine: Database):
    await run_in_threadpool(validate_batch_chapters, engine, project_id, payload.chapter_ids, user.id)
    return generation_jobs.store.start(
        account_id=user.id, key=f"batch-draft:{project_id}", kind="batch_draft",
        title="批量生成章节正文", project_id=project_id, resource_id=project_id,
        operation=lambda: write_batch_drafts(project_id, payload, user, engine)).summary()


@router.post("/outlines/{outline_id}/rewrite/tasks", status_code=202, summary="后台重写大纲")
async def start_rewrite_outline(outline_id: RowId, payload: OutlineRequest, user: CurrentAccount, engine: Database):
    project_id = await run_in_threadpool(task_project, engine, "novel_outline", outline_id, user.id)
    return generation_jobs.store.start(account_id=user.id, key=f"outline:{project_id}", kind="outline",
        title="重写小说大纲", project_id=project_id, resource_id=outline_id,
        operation=lambda: rewrite_outline(outline_id, payload, user, engine)).summary()


@router.post("/chapters/{chapter_id}/rewrite/tasks", status_code=202, summary="后台重写正文")
async def start_rewrite_draft(chapter_id: RowId, payload: DraftRequest, user: CurrentAccount, engine: Database):
    project_id = await run_in_threadpool(task_project, engine, "novel_chapter", chapter_id, user.id)
    return generation_jobs.store.start(account_id=user.id, key=f"draft:{chapter_id}", kind="draft",
        title="重写章节正文", project_id=project_id, resource_id=chapter_id,
        operation=lambda: rewrite_draft(chapter_id, payload, user, engine)).summary()


@router.post("/chapters/{chapter_id}/polish/tasks", status_code=202, summary="后台润色正文")
async def start_polish_draft(chapter_id: RowId, payload: DraftRequest, user: CurrentAccount, engine: Database):
    project_id = await run_in_threadpool(task_project, engine, "novel_chapter", chapter_id, user.id)
    return generation_jobs.store.start(account_id=user.id, key=f"polish:{chapter_id}", kind="draft",
        title="润色章节正文", project_id=project_id, resource_id=chapter_id,
        operation=lambda: polish_draft(chapter_id, payload, user, engine)).summary()


@router.post("/chapters/{chapter_id}/continue/tasks", status_code=202, summary="后台续写正文并追加保存")
async def start_continue_draft(chapter_id: RowId, payload: DraftRequest, user: CurrentAccount, engine: Database):
    project_id = await run_in_threadpool(task_project, engine, "novel_chapter", chapter_id, user.id)
    return generation_jobs.store.start(account_id=user.id, key=f"continue:{chapter_id}", kind="draft",
        title="续写章节正文", project_id=project_id, resource_id=chapter_id,
        operation=lambda: continue_draft(chapter_id, payload, user, engine)).summary()


@router.post("/chapters/{chapter_id}/review/tasks", status_code=202, summary="后台审读正文")
async def start_review(chapter_id: RowId, payload: WritingInput, user: CurrentAccount, engine: Database):
    project_id = await run_in_threadpool(task_project, engine, "novel_chapter", chapter_id, user.id)
    return generation_jobs.store.start(account_id=user.id, key=f"review:{chapter_id}", kind="review",
        title="审读章节正文", project_id=project_id, resource_id=chapter_id,
        operation=lambda: review_chapter(chapter_id, payload, user, engine)).summary()


@router.post("/chapters/{chapter_id}/character-progress/tasks", status_code=202,
             summary="后台分析章节人物正文进展")
async def start_character_progress(chapter_id: RowId, payload: WritingInput, user: CurrentAccount, engine: Database):
    project_id = await run_in_threadpool(task_project, engine, "novel_chapter", chapter_id, user.id)
    with transaction(engine) as connection:
        chapter = response_row(get_row(connection, tables["novel_chapter"], chapter_id),
                               legacy_json_columns(connection, "novel_chapter"))
    if not chapter["content"].strip():
        raise HTTPException(409, "该章节还没有正文，无法分析人物进展")
    return generation_jobs.store.start(account_id=user.id, key=f"character-progress:{chapter_id}", kind="character_progress",
        title="分析本章人物进展", project_id=project_id, resource_id=chapter_id,
        operation=lambda: analyze_character_progress(chapter_id, payload, user, engine)).summary()


def chapter_content(engine, chapter_id: int) -> str:
    chapter = tables["novel_chapter"]
    with engine.connect() as connection:
        return connection.execute(select(chapter.c.content).where(chapter.c.id == chapter_id)).scalar() or ""


async def humanize_chapter_text(chapter_id: int, payload: HumanizeRequest, user: CurrentAccount,
                                engine: Database) -> dict:
    await run_in_threadpool(require_resource, engine, "novel_chapter", chapter_id, user.id)
    context = await load_context(chapter_context, chapter_id, False, True)
    context = await attach_chapter_characters(engine, chapter_id, context)
    context = await attach_project_facts(engine, context)
    before = scan(context["chapter"]["content"])
    context["humanizer_skill"] = humanizer_prompt()
    context["ai_tells"] = before
    context["strength"] = payload.strength
    artifact = await generate(agents.HUMANIZE, context,
                              WritingInput(instruction=payload.instruction, model=payload.model))
    emit_generation_event("status", message="改写完成，正在校验并替换正文…")
    receipt = await run_in_threadpool(save_rewritten_draft, engine, chapter_id, artifact.content,
                                      context["chapter"])
    after = scan(artifact.content)
    warning = (f"AI 痕迹从 {before['total']} 处降到 {after['total']} 处。" if after["total"] < before["total"]
               else f"改写完成，AI 痕迹仍有 {after['total']} 处，可以再跑一次或手工修。")
    return {"chapter_id": chapter_id, "word_count": receipt.word_count,
            "tells_before": before, "tells_after": after,
            "changes": [row.model_dump() for row in artifact.changes],
            "summary": artifact.summary, "warning": warning}


@router.get("/chapters/{chapter_id}/ai-tells", summary="扫描本章 AI 痕迹（不调用模型）")
async def chapter_ai_tells(chapter_id: RowId, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_chapter", chapter_id, user.id)
    text = await run_in_threadpool(chapter_content, engine, chapter_id)
    if not text.strip():
        raise HTTPException(409, "本章还没有正文，无法扫描 AI 痕迹")
    report = scan(text)
    return {"chapter_id": chapter_id, "chars": sum(not ch.isspace() for ch in text),
            **report, "suggestion": summary_line(report)}


@router.post("/chapters/{chapter_id}/humanize", summary="减弱本章 AI 痕迹并替换正文（同步）")
async def humanize_chapter(chapter_id: RowId, payload: HumanizeRequest, user: CurrentAccount,
                           engine: Database):
    return await humanize_chapter_text(chapter_id, payload, user, engine)


@router.post("/chapters/{chapter_id}/humanize/tasks", status_code=202, summary="后台减弱本章 AI 痕迹")
async def start_humanize(chapter_id: RowId, payload: HumanizeRequest, user: CurrentAccount,
                         engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_chapter", chapter_id, user.id)
    project_id = await run_in_threadpool(task_project, engine, "novel_chapter", chapter_id, user.id)
    return generation_jobs.store.start(
        account_id=user.id, key=f"humanize:{chapter_id}:{uuid4().hex}", kind="humanize",
        title="减弱 AI 痕迹", project_id=project_id, resource_id=chapter_id,
        request={"chapter_id": chapter_id, "strength": payload.strength, "model": payload.model},
        operation=lambda: humanize_chapter_text(chapter_id, payload, user, engine)).summary()


# 体检里能交给模型按章修的结论类型；章号连续性这类跨章结构问题不自动修。
FIXABLE_HEALTH_KINDS = {"quote", "words", "summary", "fact", "voice", "ending", "rhythm",
                        "dialogue", "repeats", "shape"}


def load_chapter_summaries(engine, project_id: int, chapter_ids) -> dict:
    chapter = tables["novel_chapter"]
    statement = select(chapter.c.id, chapter.c.chapter_number, chapter.c.title).where(
        chapter.c.project_id == project_id, chapter.c.id.in_(list(chapter_ids)))
    with engine.connect() as connection:
        return {int(row["id"]): dict(row) for row in connection.execute(statement).mappings()}


async def fix_health_chapter(project_id: int, chapter_id: int, number: int, title: str, items,
                            payload, user: CurrentAccount, engine: Database) -> dict:
    """修一章：只用这一章的体检结论，成功返回本章的改动说明。"""
    if all(item.kind == "summary" for item in items):
        # 只缺事后摘要时直接补摘要，不重写正文。
        await refresh_chapter_summary(chapter_id, payload, user, engine)
        return {"chapter_id": chapter_id, "chapter_number": number, "title": title or "",
                "word_count": 0, "notes": ["已补生成事后摘要"]}
    context = await load_context(chapter_context, chapter_id, False, True)
    context = await attach_chapter_characters(engine, chapter_id, context)
    context = await attach_project_facts(engine, context)
    context["health_issues"] = [{"kind": item.kind, "level": item.level, "detail": item.detail}
                                for item in items]
    artifact = await generate(agents.HEALTH_FIX, context, WritingInput(
        instruction=payload.instruction, model=payload.model))
    receipt = await run_in_threadpool(save_rewritten_draft, engine, chapter_id,
                                      artifact.content, context["chapter"])
    return {"chapter_id": chapter_id, "chapter_number": number, "title": title or "",
            "word_count": receipt.word_count, "notes": list(artifact.notes)}


async def fix_health_findings(project_id: int, payload, user: CurrentAccount, engine: Database) -> dict:
    grouped, warnings = {}, []
    for item in payload.items:
        if item.kind not in FIXABLE_HEALTH_KINDS:
            warnings.append(f"第 {item.chapter or ''} 章的「{item.kind}」暂不支持自动修复")
            continue
        if item.chapter_id is None:
            warnings.append("有结论缺少章节定位，已跳过；请重新体检后再修")
            continue
        grouped.setdefault(int(item.chapter_id), []).append(item)
    if not grouped:
        raise HTTPException(422, "没有可自动修复的结论")
    rows = await run_in_threadpool(load_chapter_summaries, engine, project_id, grouped)
    results, failed = [], 0
    for chapter_id, items in grouped.items():
        row = rows.get(chapter_id)
        if row is None:
            failed += 1
            warnings.append("有结论指向的章节已不存在，已跳过")
            continue
        number = row["chapter_number"]
        title = row.get("title") or ""
        emit_generation_event("status", message=f"正在修复第 {number} 章（{len(items)} 条结论）…")
        # 每章一个独立子任务：任务中心一行，失败只跳过这一章。
        try:
            results.append(await run_child(
                account_id=user.id, kind="health_fix", title=f"体检修复 · 第 {number} 章",
                project_id=project_id, resource_id=chapter_id, extra={"chapter_id": chapter_id},
                operation=lambda cid=chapter_id, n=number, t=title, its=items: fix_health_chapter(
                    project_id, cid, n, t, its, payload, user, engine)))
        except HTTPException as exc:
            failed += 1
            warnings.append(f"第 {number} 章：{exc.detail}")
        except Exception:
            logger.exception("体检修复失败：项目=%s，章节=%s", project_id, chapter_id)
            failed += 1
            warnings.append(f"第 {number} 章：修复过程异常，原文未改")
    return {"project_id": project_id, "fixed_count": len(results), "failed_count": failed,
            "chapters": results, "warnings": warnings[:10]}


@router.post("/projects/{project_id}/health/fixes/tasks", status_code=202,
             summary="按体检结论 AI 修复对应章节")
async def start_health_fix(project_id: RowId, payload: HealthFixRequest, user: CurrentAccount,
                           engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    return generation_jobs.store.start(
        account_id=user.id, key=f"health-fix:{project_id}:{uuid4().hex}", kind="health_fix",
        title=f"体检修复 · {len(payload.items)} 条", project_id=project_id,
        request={"items": [item.model_dump() for item in payload.items]},
        operation=lambda: fix_health_findings(project_id, payload, user, engine)).summary()


def scan_project_chapters(engine, project_id: int) -> list[dict]:
    """整本扫描 AI 痕迹：只读、不调模型，按密度降序返回。"""
    chapter = tables["novel_chapter"]
    statement = select(chapter.c.id, chapter.c.chapter_number, chapter.c.title, chapter.c.content,
                       chapter.c.word_count).where(
        chapter.c.project_id == project_id, chapter.c.content != "").order_by(chapter.c.chapter_number)
    rows = []
    with engine.connect() as connection:
        for row in connection.execute(statement).mappings():
            report = scan(row["content"])
            rows.append({
                "chapter_id": int(row["id"]), "chapter_number": row["chapter_number"],
                "title": row.get("title") or "", "chars": sum(not ch.isspace() for ch in row["content"]),
                "total": report["total"], "per_1000": report["per_1000"],
                "labels": [f"{item['label']}×{item['count']}" for item in report["findings"][:3]],
                "level": level_for_tells(report) or "ok",
            })
    rows.sort(key=lambda item: (-item["per_1000"], item["chapter_number"]))
    return rows


@router.get("/projects/{project_id}/ai-tells", summary="整本扫描 AI 痕迹（不调用模型）")
async def project_ai_tells(project_id: RowId, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    rows = await run_in_threadpool(scan_project_chapters, engine, project_id)
    return {"project_id": project_id, "chapters": rows,
            "total": sum(row["total"] for row in rows),
            "high_count": sum(1 for row in rows if row["level"] in {"advise", "fix"})}


async def batch_humanize(project_id: int, payload, user: CurrentAccount, engine: Database) -> dict:
    """逐章拆成子任务：任务中心每章一行，进度页能看到每一章的状态。"""
    rows = await run_in_threadpool(load_chapter_summaries, engine, project_id, payload.chapter_ids)
    parent_job_id = generation_jobs.current_job_id()
    results, warnings = [], []
    for chapter_id in payload.chapter_ids:
        row = rows.get(int(chapter_id))
        if row is None:
            warnings.append(f"章节 {chapter_id} 已不存在，已跳过")
            continue
        number = row["chapter_number"]
        emit_generation_event("status", message=f"正在消痕第 {number} 章…")
        child = generation_jobs.store.start(
            account_id=user.id, key=f"humanize-chapter:{chapter_id}:{uuid4().hex}",
            kind="humanize", title=f"AI 消痕 · 第 {number} 章", project_id=project_id,
            resource_id=chapter_id,
            request={"parent_job_id": parent_job_id, "chapter_id": chapter_id},
            operation=lambda cid=int(chapter_id): humanize_chapter_text(
                cid, HumanizeRequest(strength=payload.strength, instruction=payload.instruction,
                                     model=payload.model), user, engine))
        try:
            receipt = await generation_jobs.store.wait(child)
        except HTTPException as exc:
            warnings.append(f"第 {number} 章：{exc.detail}")
            continue
        if not receipt:
            warnings.append(f"第 {number} 章：没有返回结果，原文未改")
            continue
        results.append({"chapter_id": chapter_id, "chapter_number": number,
                        "title": row.get("title") or "", "word_count": receipt["word_count"],
                        "total_before": receipt["tells_before"]["total"],
                        "total_after": receipt["tells_after"]["total"],
                        "per_1000_before": receipt["tells_before"]["per_1000"],
                        "per_1000_after": receipt["tells_after"]["per_1000"],
                        "changes": len(receipt["changes"])})
    if not results:
        reason = warnings[0] if warnings else ""
        raise HTTPException(502, f"所选章节都没有改写成功：{reason}")
    return {"project_id": project_id, "fixed_count": len(results),
            "failed_count": len(payload.chapter_ids) - len(results),
            "chapters": results, "warnings": warnings[:10]}


@router.post("/projects/{project_id}/humanize/tasks", status_code=202,
             summary="批量减弱所选章节的 AI 痕迹")
async def start_batch_humanize(project_id: RowId, payload: BatchHumanizeRequest,
                               user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    return generation_jobs.store.start(
        account_id=user.id, key=f"humanize-batch:{project_id}:{uuid4().hex}", kind="humanize_batch",
        title=f"AI 消痕 · {len(payload.chapter_ids)} 章", project_id=project_id,
        request={"chapter_ids": payload.chapter_ids, "strength": payload.strength},
        operation=lambda: batch_humanize(project_id, payload, user, engine)).summary()
