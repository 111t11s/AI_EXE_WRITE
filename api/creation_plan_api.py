"""创作工作台：世界观种子与后续势力/角色草稿的入口。"""

from __future__ import annotations

from uuid import uuid4

from pydantic import BaseModel, Field
from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, insert, select, update
from starlette.concurrency import run_in_threadpool

from agents import writing_agents as agents
from agents.faction_structures import (common_faction_names, faction_structure_guide,
                                       historical_name_sources, historical_name_suffixes)
from agents.llm_streaming import THINKING_MODE, emit_generation_event
from api import batch_jobs, generation_jobs
from api.account_api import CurrentAccount
from api.character_protagonist import normalize_single_protagonist
from api.database import Database, transaction
from api.novel_tables import tables
from api.ownership import require_resource
from api.writing_schemas import (CreationCharacterDraft, CreationEntityReceipt, CreationEntityUpdate,
                                 CreationEntityLock, CreationFactionDraft, CreationPlanReceipt, CreationWorldSeed,
                                 CreationMessageReceipt, CreationMessageRequest, CreationEntityVersionReceipt,
                                 CreationAllocationRequest, CreationCalibration,
                                 CreationSeedOptionRequest, CreationSeedDraft,
                                 CreationTemplateRefs,
                                 CreationCalibrationRequest,
                                 WritingInput)
from api.creation_allocation import (allocation_brief, allocation_coverage_errors,
                                    character_appearance_errors)
from api.outline_plan import build_ledger, save_ledger_snapshot
from api.volume_budget import VolumeBudgetError, parse_ratio, volume_budget
from core.models import ModelProfileError, resolve_profile
from pydantic import ValidationError
from db import creation_plans as creation_db
from db import character_templates as character_template_db
from db import plot_templates as plot_template_db
from db import world_templates as world_template_db


router = APIRouter(prefix="/creation-plans", tags=["创作工作台"])


def _selected_templates(engine, account_id: int, plan: dict) -> dict:
    refs = plan.get("template_refs") or {}
    world_ids = {int(item) for item in (refs.get("world_ids") or [])}
    character_ids = {int(item) for item in (refs.get("character_ids") or [])}
    plot_ids = {int(item) for item in (refs.get("plot_ids") or [])}
    worlds = [item for item in world_template_db.list_templates(engine, account_id, limit=200)
              if int(item["id"]) in world_ids]
    characters = [item for item in character_template_db.list_templates(engine, account_id, limit=200)
                  if int(item["id"]) in character_ids]
    plots = [item for item in plot_template_db.list_templates(engine, account_id, limit=200)
             if int(item["id"]) in plot_ids]
    return {"world_templates": worlds, "character_templates": characters, "plot_templates": plots}


async def _template_context(engine, account_id: int, plan: dict | None) -> dict:
    if not plan:
        return {}
    return await run_in_threadpool(_selected_templates, engine, account_id, plan)


async def _generate(role, context, payload: WritingInput):
    try:
        profile = resolve_profile(payload.model)
    except ModelProfileError as exc:
        raise HTTPException(422, str(exc)) from None
    request = payload.model_dump()
    request.pop("model", None)
    thinking = request.pop("thinking", None)
    token = THINKING_MODE.set(thinking)
    try:
        return await run_in_threadpool(agents.generate, role, {**context, "request": request}, profile)
    finally:
        THINKING_MODE.reset(token)


def _project(engine, project_id: int, account_id: int) -> dict:
    project = tables["novel_project"]
    with transaction(engine) as connection:
        row = connection.execute(select(project).where(
            project.c.id == project_id,
            project.c.account_id == account_id)).mappings().first()
    if not row:
        raise HTTPException(404, "作品不存在")
    return {key: row[key] for key in row.keys()}


def _materialize_locked(engine, account_id: int, project_id: int, plan_id: int) -> dict[str, int]:
    """把定稿势力/角色同步到正式档案；草稿版本变化时更新，未变化时复用。"""
    factions = [item for item in creation_db.list_entities(engine, account_id, plan_id, "faction")
                if item["locked"]]
    characters = [item for item in creation_db.list_entities(engine, account_id, plan_id, "character")
                  if item["locked"]]
    if not factions or not characters:
        raise HTTPException(409, "请先把至少一个势力和一个角色定稿")
    world, faction_table, character_table = (
        tables["novel_world"], tables["novel_faction"], tables["novel_character"])
    marks = []
    with transaction(engine) as connection:
        world_id = connection.scalar(select(world.c.id).where(
            world.c.project_id == project_id, world.c.is_current.is_(True)).order_by(
            world.c.version_no.desc()))
        if not world_id:
            raise HTTPException(409, "请先为作品设置当前世界观")
        faction_ids = {row["name"]: int(row["id"]) for row in connection.execute(select(
            faction_table.c.id, faction_table.c.name).where(
            faction_table.c.world_id == world_id)).mappings()}
        for item in factions:
            draft = item["draft"]
            name = str(draft.get("name") or item["name"]).strip()[:160]
            if not name:
                continue
            formal_id = faction_ids.get(name)
            unchanged = (formal_id and item.get("finalized_id") == formal_id
                         and item.get("finalized_version") == item["version"])
            if unchanged:
                marks.append((item["id"], formal_id, item["version"]))
                continue
            relations = "；".join(
                f"{rel.get('target', '')}：{rel.get('relation', '')}（{rel.get('summary', '')}）"
                for rel in (draft.get("relations") or []) if isinstance(rel, dict))
            values = {
                "world_id": world_id, "name": name, "faction_type": "创作工作台",
                "alignment": str(draft.get("alignment") or "")[:20],
                "behavior": str(draft.get("behavior") or "")[:16],
                "summary": str(draft.get("history") or "")[:20000],
                "goal": str(draft.get("goal") or "")[:4000],
                "leader": "", "territory": "",
                "strengths": str(draft.get("resources") or "")[:20000],
                "weaknesses": str(draft.get("internal_conflicts") or "")[:20000],
                "relationships": relations[:20000],
            }
            if formal_id:
                connection.execute(update(faction_table).where(
                    faction_table.c.id == formal_id).values(**values))
            else:
                connection.execute(insert(faction_table).values(**values))
                formal_id = int(connection.scalar(select(faction_table.c.id).where(
                    faction_table.c.world_id == world_id, faction_table.c.name == name)))
                faction_ids[name] = formal_id
            marks.append((item["id"], formal_id, item["version"]))
        character_ids = {row["name"]: int(row["id"]) for row in connection.execute(select(
            character_table.c.id, character_table.c.name).where(
            character_table.c.project_id == project_id)).mappings()}
        for item in characters:
            draft = item["draft"]
            name = str(draft.get("name") or item["name"]).strip()[:160]
            if not name:
                continue
            formal_id = character_ids.get(name)
            unchanged = (formal_id and item.get("finalized_id") == formal_id
                         and item.get("finalized_version") == item["version"])
            if unchanged:
                marks.append((item["id"], formal_id, item["version"]))
                continue
            faction_id = faction_ids.get(str(draft.get("faction") or "").strip())
            values = {
                "project_id": project_id, "faction_id": faction_id, "name": name,
                "role": str(draft.get("role") or "角色")[:160],
                "summary": f"{draft.get('role') or '角色'}：{str(draft.get('motivation') or '')[:180]}"[:4000],
                "personality": str(draft.get("conflict") or "")[:20000],
                "background": str(draft.get("autobiography") or "")[:20000],
                "goal": str(draft.get("motivation") or "")[:4000],
                "motivation": str(draft.get("motivation") or "")[:4000],
                "weakness": str(draft.get("secret") or "")[:4000],
                "character_arc": str(draft.get("arc") or "")[:4000],
                "abilities": "", "gender": str(draft.get("gender") or "")[:8],
                "age": str(draft.get("age") or "")[:80],
                "appearance": str(draft.get("appearance") or "")[:4000],
                "speech_style": str(draft.get("speech_style") or "")[:2000],
            }
            if formal_id:
                connection.execute(update(character_table).where(
                    character_table.c.id == formal_id).values(**values))
            else:
                connection.execute(insert(character_table).values(**values))
                formal_id = int(connection.scalar(select(character_table.c.id).where(
                    character_table.c.project_id == project_id,
                    character_table.c.name == name)))
                character_ids[name] = formal_id
            marks.append((item["id"], formal_id, item["version"]))
    for entity_id, formal_id, version in marks:
        creation_db.mark_finalized(engine, account_id, entity_id, formal_id, version)
    return character_ids


def _ensure_seed_world(engine, project_id: int, seed) -> None:
    """新书还没有正式世界观时，用种子补一个最小当前世界，供势力/大纲链路使用。"""
    world = tables["novel_world"]
    with transaction(engine) as connection:
        current = connection.scalar(select(world.c.id).where(
            world.c.project_id == project_id, world.c.is_current.is_(True)).order_by(
            world.c.version_no.desc()).limit(1))
        if current:
            return
        version = (connection.scalar(select(func.max(world.c.version_no)).where(
            world.c.project_id == project_id)) or 0) + 1
        connection.execute(world.insert().values(
            project_id=project_id, version_no=version, title="世界观种子",
            summary=seed.summary, era=seed.era,
            rules="\n".join(seed.rules), cultures="", is_current=True))


def _plan_or_404(engine, account_id: int, plan_id: int) -> dict:
    plan = creation_db.get_plan(engine, account_id, plan_id)
    if not plan:
        raise HTTPException(404, "创作计划不存在")
    return plan


@router.get("/projects/{project_id}", response_model=CreationPlanReceipt, summary="读取或创建创作工作台计划")
async def get_project_plan(project_id: int, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    plan = await run_in_threadpool(creation_db.get_or_create, engine, user.id, project_id)
    return CreationPlanReceipt(**plan)


@router.get("/{plan_id}", response_model=CreationPlanReceipt, summary="读取创作工作台计划")
async def get_plan(plan_id: int, user: CurrentAccount, engine: Database):
    plan = await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    return CreationPlanReceipt(**plan)


@router.put("/{plan_id}/world-seed/draft", response_model=CreationPlanReceipt,
            summary="保存世界观种子逐题草稿")
async def save_seed_draft(plan_id: int, payload: CreationSeedDraft, user: CurrentAccount,
                          engine: Database):
    await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    plan = await run_in_threadpool(
        creation_db.save_seed_draft, engine, user.id, plan_id, payload.model_dump(mode="json"))
    if not plan:
        raise HTTPException(404, "创作计划不存在")
    return CreationPlanReceipt(**plan)


@router.put("/{plan_id}/template-refs", response_model=CreationPlanReceipt,
            summary="保存创作工作台选中的角色/剧情模板")
async def save_template_refs(plan_id: int, payload: CreationTemplateRefs, user: CurrentAccount,
                             engine: Database):
    await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    plan = await run_in_threadpool(
        creation_db.save_template_refs, engine, user.id, plan_id, payload.model_dump(mode="json"))
    if not plan:
        raise HTTPException(404, "创作计划不存在")
    return CreationPlanReceipt(**plan)


@router.post("/{plan_id}/world-seed/candidates", summary="按模板融合生成 3 个世界观种子候选")
async def world_seed_candidates(plan_id: int, payload: WritingInput, user: CurrentAccount,
                                engine: Database):
    plan = await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    project = await run_in_threadpool(_project, engine, plan["project_id"], user.id)
    templates = await _template_context(engine, user.id, plan)
    context = {"project": project, "creation_plan": plan, "seed_draft": plan.get("seed_draft") or {},
               **templates}
    artifact = await _generate(agents.CREATION_WORLD_SEED_OPTIONS, context, payload)
    return {"candidates": [item.model_dump(mode="json") for item in artifact.seeds]}


@router.put("/{plan_id}/world-seed", response_model=CreationPlanReceipt, summary="保存世界观种子")
async def save_world_seed(plan_id: int, payload: CreationWorldSeed, user: CurrentAccount,
                          engine: Database):
    await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    plan = await run_in_threadpool(
        creation_db.save_world_seed, engine, user.id, plan_id, payload.model_dump(mode="json"))
    if not plan:
        raise HTTPException(404, "创作计划不存在")
    await run_in_threadpool(_ensure_seed_world, engine, plan["project_id"], payload)
    plan = await run_in_threadpool(
        creation_db.save_seed_draft, engine, user.id, plan_id,
        {"seed": payload.model_dump(mode="json"), "step": 9, "direction": ""})
    return CreationPlanReceipt(**plan)


@router.post("/{plan_id}/adopt-stage-constructs",
             summary="把新建小说阶段构造带入创作工作台，跳过世界观种子卡片")
async def adopt_stage_constructs(plan_id: int, user: CurrentAccount, engine: Database):
    """为从新建小说最终流程创建的项目补齐种子、当前世界与工作台实体。"""
    plan = await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    constructs = plan.get("stage_constructs") or {}
    if not constructs:
        return {"plan": plan, "imported_factions": 0, "imported_characters": 0}
    project = await run_in_threadpool(_project, engine, plan["project_id"], user.id)
    if not plan.get("world_seed"):
        seed = _stage_constructs_seed(project, constructs)
        await run_in_threadpool(
            creation_db.save_world_seed, engine, user.id, plan_id, seed.model_dump(mode="json"))
        await run_in_threadpool(_ensure_seed_world, engine, plan["project_id"], seed)
        await run_in_threadpool(
            creation_db.save_seed_draft, engine, user.id, plan_id,
            {"seed": seed.model_dump(mode="json"), "step": 9, "direction": ""})
        plan = await run_in_threadpool(creation_db.get_plan, engine, user.id, plan_id)
    imported_factions = 0
    imported_characters = 0
    existing_factions = await run_in_threadpool(_factions, engine, user.id, plan_id)
    if not existing_factions and constructs.get("factions"):
        drafts = [_stage_construct_faction_draft(item) for item in constructs["factions"]
                  if isinstance(item, dict) and str(item.get("name") or "").strip()]
        if drafts:
            await run_in_threadpool(
                creation_db.replace_entities, engine, user.id, plan_id, "faction", drafts)
            imported_factions = len(drafts)
    existing_characters = await run_in_threadpool(
        creation_db.list_entities, engine, user.id, plan_id, "character")
    if not existing_characters and constructs.get("characters"):
        lifecycle = constructs.get("lifecycle_plan") or {}
        drafts = [_stage_construct_character_draft(item, lifecycle)
                  for item in constructs["characters"]
                  if isinstance(item, dict) and str(item.get("name") or "").strip()]
        if drafts:
            await run_in_threadpool(
                creation_db.replace_entities, engine, user.id, plan_id, "character", drafts)
            imported_characters = len(drafts)
    if imported_factions or imported_characters:
        stage = "characters" if imported_characters else "factions"
        plan = await run_in_threadpool(
            creation_db.update_stage, engine, user.id, plan_id, stage)
    return {"plan": plan, "imported_factions": imported_factions,
            "imported_characters": imported_characters}


@router.post("/{plan_id}/world-seed/tasks", status_code=202, summary="生成世界观种子")
async def start_world_seed(plan_id: int, payload: WritingInput, user: CurrentAccount,
                           engine: Database):
    plan = await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    project = await run_in_threadpool(_project, engine, plan["project_id"], user.id)

    async def operation():
        context = {"project": project, "creation_plan": plan,
               **await _template_context(engine, user.id, plan)}
        emit_generation_event("status", message="正在根据题材与写作要求建立世界观种子…")
        artifact = await _generate(agents.CREATION_WORLD_SEED, context, payload)
        saved = await run_in_threadpool(
            creation_db.save_world_seed, engine, user.id, plan_id, artifact.model_dump(mode="json"))
        if not saved:
            raise HTTPException(404, "创作计划不存在")
        await run_in_threadpool(_ensure_seed_world, engine, plan["project_id"], artifact)
        emit_generation_event("status", message="世界观种子已保存，可以继续补充势力与角色。")
        return artifact.model_dump(mode="json")

    return generation_jobs.store.start(
        account_id=user.id,
        key=f"creation-world-seed:{plan_id}:{uuid4().hex}",
        kind="creation_world_seed",
        title="创作工作台 · 世界观种子",
        project_id=plan["project_id"],
        resource_id=plan_id,
        request={"plan_id": plan_id, "instruction": payload.instruction, "model": payload.model},
        operation=operation,
    ).summary()

ENTITY_MODELS = {"faction": CreationFactionDraft, "character": CreationCharacterDraft}


def _validate_entity(kind: str, draft: dict) -> dict:
    model = ENTITY_MODELS.get(kind)
    if not model:
        raise HTTPException(422, "不支持的实体类型")
    try:
        return model.model_validate(draft).model_dump(mode="json")
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        location = ".".join(str(item) for item in first.get("loc", ()))
        message = first.get("msg", "草稿字段不合法")
        raise HTTPException(422, f"草稿校验失败（{location or 'draft'}）：{message}") from exc


def _require_seed(plan: dict) -> dict:
    seed = plan.get("world_seed")
    if not seed:
        raise HTTPException(409, "请先保存世界观种子，再生成势力或角色")
    return seed


def _clip_text(value, limit: int, fallback: str = "") -> str:
    text = str(value or "").strip() or fallback
    return text[:limit]


def _stage_constructs_seed(project: dict, constructs: dict) -> CreationWorldSeed:
    """把新建小说阶段构造转换成创作工作台可用的一次性世界观种子。"""
    world = constructs.get("world") or {}
    skeleton = constructs.get("plot_skeleton") or {}
    title = str(project.get("title") or "未命名作品").strip() or "未命名作品"
    setting = str(project.get("setting") or project.get("premise") or "").strip()
    world_summary = str(world.get("summary") or "").strip()
    skeleton_summary = str(skeleton.get("summary") or "").strip()
    core = _clip_text(world_summary or skeleton_summary or setting or title, 400, title)
    if len(core) < 2:
        core = f"{core or title}核心"
    era = _clip_text(project.get("setting") or project.get("genre") or "异世大陆", 300, "异世大陆")
    if len(era) < 2:
        era = "异世大陆"
    tone = _clip_text(project.get("tone") or "热血爽快", 200, "热血爽快")
    rules = []
    for source in (world.get("key_points"), skeleton.get("key_points")):
        if isinstance(source, list):
            for item in source:
                if isinstance(item, str) and item.strip():
                    rules.append(item.strip()[:600])
    if len(rules) < 3:
        rules.extend([
            f"{title}的世界规则以阶段构造为准",
            "力量使用必须付出代价",
            "势力冲突必须推动剧情升级",
        ])
    rules = rules[:6]
    power_system = _clip_text(world_summary or setting, 1200,
                              "力量体系以阶段构造世界观与融合骨架为准")
    hook = ""
    if isinstance(skeleton.get("key_points"), list):
        hook = next((item.strip() for item in skeleton["key_points"]
                     if isinstance(item, str) and item.strip()), "")
    hook = _clip_text(hook or skeleton_summary or core, 600, "开局冲突由融合骨架确定")
    if len(hook) < 2:
        hook = "开局冲突由融合骨架确定"
    summary = _clip_text(skeleton_summary or setting or core, 1000, f"{title}的阶段构造设定")
    if len(summary) < 10:
        summary = (summary + "；阶段构造设定已确认")[:1000]
    return CreationWorldSeed(
        core_concept=core, era=era, tone=tone, rules=rules,
        power_system=power_system, constraints=[], taboo="", hook=hook, summary=summary,
    )


def _stage_construct_faction_draft(item: dict) -> dict:
    name = _clip_text(item.get("name"), 80)
    goal = _clip_text(item.get("goal"), 600, f"{name}维护自身利益")
    if len(goal) < 2:
        goal = f"{name}维护自身利益"
    history_parts = [
        item.get("base_power"), item.get("special_power"), item.get("special_limit"),
        item.get("conflict"), item.get("relation"), item.get("resources"),
    ]
    history = "；".join(str(part).strip() for part in history_parts if str(part or "").strip())
    if len(history) < 30:
        history = f"{name}在新建小说阶段构造中被确认为关键势力；{history or goal}"[:2000]
    payload = {
        "name": name,
        "alignment": item.get("alignment") or "",
        "behavior": item.get("behavior") or "",
        "goal": goal,
        "structure": _clip_text(item.get("structure"), 3000),
        "history": history[:2000],
        "resources": _clip_text(item.get("resources"), 800),
        "internal_conflicts": _clip_text(item.get("conflict"), 600),
        "current_pressure": _clip_text(item.get("special_limit"), 400),
        "relations": [],
        "hooks": [],
    }
    return CreationFactionDraft.model_validate(payload).model_dump(mode="json")


def _stage_construct_character_draft(item: dict, lifecycle: dict | None = None) -> dict:
    name = _clip_text(item.get("name"), 80)
    role = _clip_text(item.get("role") or item.get("template_role_position"), 80, "阶段角色")
    motivation = _clip_text(item.get("motivation"), 600, "推动自身目标并承担剧情代价")
    conflict = _clip_text(item.get("conflict"), 600, "外部阻力与自身局限")
    arc = _clip_text(item.get("arc"), 800)
    identity = _clip_text(item.get("identity"), 500)
    traits = item.get("traits") or []
    autobiography = "；".join(part for part in [
        identity, motivation, conflict, arc,
        ("特征：" + "、".join(str(trait) for trait in traits if str(trait).strip())) if traits else "",
    ] if part)
    if len(autobiography) < 600:
        filler = (
            f"该角色由新建小说阶段构造带入创作工作台，已在剧情骨架中承担{role}的剧情功能；"
            "后续可在创作工作台继续完善出场卷、铺垫卷、关系变化与关键选择。"
        )
        while len(autobiography) < 600:
            autobiography += filler
    assignment = None
    for entry in ((lifecycle or {}).get("characters") or []):
        if str(entry.get("name") or "").strip() == name:
            assignment = entry
            break
    appearance_plan = ""
    if assignment:
        active = assignment.get("active_nodes") or []
        appearance_plan = (
            f"生命周期：{assignment.get('lifecycle_stage') or '未标注'}；"
            f"活跃节点：{'、'.join(str(node) for node in active)}"
        )[:800]
    payload = {
        "name": name,
        "debut_volume": 1,
        "setup_volume": 0,
        "appearance_plan": appearance_plan,
        "foreshadow_plan": "",
        "role": role,
        "gender": "",
        "age": "",
        "faction": _clip_text(item.get("faction"), 80),
        "motivation": motivation,
        "conflict": conflict,
        "arc": arc,
        "secret": "",
        "appearance": "",
        "speech_style": "",
        "autobiography": autobiography[:2500],
        "relations": [],
        "hooks": [],
    }
    return CreationCharacterDraft.model_validate(payload).model_dump(mode="json")


def _factions(engine, account_id: int, plan_id: int) -> list[dict]:
    return creation_db.list_entities(engine, account_id, plan_id, "faction")


@router.get("/{plan_id}/entities", summary="读取创作实体草稿")
async def list_entities(plan_id: int, user: CurrentAccount, engine: Database,
                        kind: str | None = Query(default=None)):
    await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    if kind and kind not in {"faction", "character"}:
        raise HTTPException(422, "不支持的实体类型")
    items = await run_in_threadpool(creation_db.list_entities, engine, user.id, plan_id, kind)
    return {"items": [CreationEntityReceipt(**item) for item in items]}


@router.put("/{plan_id}/entities/{entity_id}", response_model=CreationEntityReceipt,
            summary="保存创作实体草稿")
async def save_entity(plan_id: int, entity_id: int, payload: CreationEntityUpdate,
                      user: CurrentAccount, engine: Database):
    await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    entity = await run_in_threadpool(creation_db.get_entity, engine, user.id, entity_id)
    if not entity or entity["plan_id"] != plan_id:
        raise HTTPException(404, "实体草稿不存在")
    draft = _validate_entity(entity["kind"], payload.draft)
    try:
        saved = await run_in_threadpool(
            creation_db.save_entity_draft, engine, user.id, entity_id, draft)
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    if not saved:
        raise HTTPException(404, "实体草稿不存在")
    return CreationEntityReceipt(**saved)


@router.delete("/{plan_id}/entities/{entity_id}", status_code=204, summary="删除创作实体草稿")
async def delete_entity(plan_id: int, entity_id: int, user: CurrentAccount, engine: Database):
    await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    entity = await run_in_threadpool(creation_db.get_entity, engine, user.id, entity_id)
    if not entity or entity["plan_id"] != plan_id:
        raise HTTPException(404, "实体草稿不存在")
    if entity["locked"]:
        raise HTTPException(409, "实体已定稿，需先解锁再删除")
    await run_in_threadpool(creation_db.delete_entity, engine, user.id, entity_id)


@router.post("/{plan_id}/factions/candidates", summary="生成势力候选（不落库）")
async def faction_candidates(plan_id: int, payload: WritingInput, user: CurrentAccount,
                             engine: Database):
    plan = await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    seed = _require_seed(plan)
    project = await run_in_threadpool(_project, engine, plan["project_id"], user.id)
    context = {"project": project, "world_seed": seed, "creation_plan": plan,
               "faction_structure_guide": faction_structure_guide(project.get("genre")),
                   "common_faction_names": common_faction_names(project.get("genre")),
                   "historical_name_sources": historical_name_sources(project.get("genre")),
                   "historical_name_suffixes": historical_name_suffixes(project.get("genre")),
               **await _template_context(engine, user.id, plan)}
    artifact = await _generate(agents.CREATION_FACTIONS, context, payload)
    return {"candidates": [item.model_dump(mode="json") for item in artifact.factions]}


class FactionCommitRequest(BaseModel):
    factions: list[CreationFactionDraft] = Field(min_length=1, max_length=20)


@router.post("/{plan_id}/factions/commit", summary="提交选中的势力候选")
async def commit_factions(plan_id: int, payload: FactionCommitRequest, user: CurrentAccount,
                          engine: Database):
    plan = await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    rows = await run_in_threadpool(
        creation_db.replace_entities, engine, user.id, plan_id, "faction",
        [item.model_dump(mode="json") for item in payload.factions])
    await run_in_threadpool(creation_db.update_stage, engine, user.id, plan_id, "factions")
    return {"items": rows}


@router.post("/{plan_id}/factions/tasks", status_code=202, summary="生成势力草稿")
async def start_factions(plan_id: int, payload: WritingInput, user: CurrentAccount,
                         engine: Database):
    plan = await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    seed = _require_seed(plan)
    project = await run_in_threadpool(_project, engine, plan["project_id"], user.id)

    async def operation():
        context = {"project": project, "world_seed": seed, "creation_plan": plan,
                   "faction_structure_guide": faction_structure_guide(project.get("genre")),
                   "common_faction_names": common_faction_names(project.get("genre")),
                   "historical_name_sources": historical_name_sources(project.get("genre")),
                   "historical_name_suffixes": historical_name_suffixes(project.get("genre")),
               **await _template_context(engine, user.id, plan)}
        emit_generation_event("status", message="正在根据世界观种子设计势力与历史…")
        artifact = await _generate(agents.CREATION_FACTIONS, context, payload)
        rows = await run_in_threadpool(
            creation_db.replace_entities, engine, user.id, plan_id, "faction",
            [item.model_dump(mode="json") for item in artifact.factions])
        await run_in_threadpool(creation_db.update_stage, engine, user.id, plan_id, "factions")
        emit_generation_event("status", message=f"已保存 {len(rows)} 个势力草稿。")
        return {"items": rows}

    return generation_jobs.store.start(
        account_id=user.id, key=f"creation-factions:{plan_id}:{uuid4().hex}",
        kind="creation_factions", title="创作工作台 · 势力草稿",
        project_id=plan["project_id"], resource_id=plan_id,
        request={"plan_id": plan_id, "instruction": payload.instruction, "model": payload.model},
        operation=operation).summary()


@router.post("/{plan_id}/characters/candidates", summary="生成角色候选（不落库）")
async def character_candidates(plan_id: int, payload: WritingInput, user: CurrentAccount,
                               engine: Database):
    plan = await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    seed = _require_seed(plan)
    factions = await run_in_threadpool(_factions, engine, user.id, plan_id)
    if not factions:
        raise HTTPException(409, "请先生成或保存至少一个势力草稿")
    project = await run_in_threadpool(_project, engine, plan["project_id"], user.id)
    context = {"project": project, "world_seed": seed, "factions": factions,
               "creation_plan": plan, **await _template_context(engine, user.id, plan)}
    artifact = await _generate(agents.CREATION_CHARACTERS, context, payload)
    normalize_single_protagonist(artifact.characters, prefer_lead_candidate=True)
    return {"candidates": [item.model_dump(mode="json") for item in artifact.characters]}


class CharacterCommitRequest(BaseModel):
    characters: list[CreationCharacterDraft] = Field(min_length=1, max_length=20)


@router.post("/{plan_id}/characters/commit", summary="提交选中的角色候选")
async def commit_characters(plan_id: int, payload: CharacterCommitRequest, user: CurrentAccount,
                            engine: Database):
    plan = await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    rows = await run_in_threadpool(
        creation_db.replace_entities, engine, user.id, plan_id, "character",
        [item.model_dump(mode="json") for item in payload.characters])
    await run_in_threadpool(creation_db.update_stage, engine, user.id, plan_id, "characters")
    return {"items": rows}


@router.post("/{plan_id}/characters/tasks", status_code=202, summary="生成角色自传草稿")
async def start_characters(plan_id: int, payload: WritingInput, user: CurrentAccount,
                           engine: Database):
    plan = await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    seed = _require_seed(plan)
    factions = await run_in_threadpool(_factions, engine, user.id, plan_id)
    if not factions:
        raise HTTPException(409, "请先生成或保存至少一个势力草稿")
    project = await run_in_threadpool(_project, engine, plan["project_id"], user.id)

    async def operation():
        context = {"project": project, "world_seed": seed, "factions": factions,
                   "creation_plan": plan, **await _template_context(engine, user.id, plan)}
        emit_generation_event("status", message="正在根据世界观与势力生成角色自传…")
        artifact = await _generate(agents.CREATION_CHARACTERS, context, payload)
        normalize_single_protagonist(artifact.characters, prefer_lead_candidate=True)
        rows = await run_in_threadpool(
            creation_db.replace_entities, engine, user.id, plan_id, "character",
            [item.model_dump(mode="json") for item in artifact.characters])
        await run_in_threadpool(creation_db.update_stage, engine, user.id, plan_id, "characters")
        emit_generation_event("status", message=f"已保存 {len(rows)} 个角色草稿。")
        return {"items": rows}

    return generation_jobs.store.start(
        account_id=user.id, key=f"creation-characters:{plan_id}:{uuid4().hex}",
        kind="creation_characters", title="创作工作台 · 角色自传",
        project_id=plan["project_id"], resource_id=plan_id,
        request={"plan_id": plan_id, "instruction": payload.instruction, "model": payload.model},
        operation=operation).summary()


@router.post("/{plan_id}/entities/{entity_id}/rewrite/tasks", status_code=202,
             summary="重写单个创作实体草稿")
async def start_entity_rewrite(plan_id: int, entity_id: int, payload: WritingInput,
                               user: CurrentAccount, engine: Database):
    plan = await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    entity = await run_in_threadpool(creation_db.get_entity, engine, user.id, entity_id)
    if not entity or entity["plan_id"] != plan_id:
        raise HTTPException(404, "实体草稿不存在")
    if entity["locked"]:
        raise HTTPException(409, "实体已定稿，需先解锁再重写")
    if entity["kind"] not in ENTITY_MODELS:
        raise HTTPException(422, "不支持的实体类型")
    role = (agents.CREATION_FACTION_REWRITE if entity["kind"] == "faction"
            else agents.CREATION_CHARACTER_REWRITE)
    seed = _require_seed(plan)
    project = await run_in_threadpool(_project, engine, plan["project_id"], user.id)

    async def operation():
        context = {"project": project, "world_seed": seed, "entity": entity,
                   "faction_structure_guide": faction_structure_guide(project.get("genre")),
                   "common_faction_names": common_faction_names(project.get("genre")),
                   "historical_name_sources": historical_name_sources(project.get("genre")),
                   "historical_name_suffixes": historical_name_suffixes(project.get("genre")),
                   "creation_plan": plan, **await _template_context(engine, user.id, plan)}
        emit_generation_event("status", message=f"正在重写{entity['name']}…")
        artifact = await _generate(role, context, payload)
        draft = artifact.model_dump(mode="json")
        draft["name"] = entity["name"]
        draft = _validate_entity(entity["kind"], draft)
        saved = await run_in_threadpool(
            creation_db.save_entity_draft, engine, user.id, entity_id, draft, "rewrite")
        return {"item": saved}

    return generation_jobs.store.start(
        account_id=user.id, key=f"creation-rewrite:{entity_id}:{uuid4().hex}",
        kind="creation_entity_rewrite", title=f"创作工作台 · 重写{entity['name']}",
        project_id=plan["project_id"], resource_id=entity_id,
        request={"entity_id": entity_id, "instruction": payload.instruction, "model": payload.model},
        operation=operation).summary()

@router.post("/{plan_id}/entities/{entity_id}/lock", response_model=CreationEntityReceipt,
             summary="定稿或解锁创作实体")
async def lock_entity(plan_id: int, entity_id: int, payload: CreationEntityLock,
                      user: CurrentAccount, engine: Database):
    await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    entity = await run_in_threadpool(creation_db.get_entity, engine, user.id, entity_id)
    if not entity or entity["plan_id"] != plan_id:
        raise HTTPException(404, "实体草稿不存在")
    if payload.locked:
        _validate_entity(entity["kind"], entity["draft"])
    saved = await run_in_threadpool(
        creation_db.set_locked, engine, user.id, entity_id, payload.locked)
    if not saved:
        raise HTTPException(404, "实体草稿不存在")
    return CreationEntityReceipt(**saved)


@router.get("/{plan_id}/entities/{entity_id}/versions", summary="读取实体版本历史")
async def entity_versions(plan_id: int, entity_id: int, user: CurrentAccount, engine: Database):
    await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    entity = await run_in_threadpool(creation_db.get_entity, engine, user.id, entity_id)
    if not entity or entity["plan_id"] != plan_id:
        raise HTTPException(404, "实体草稿不存在")
    items = await run_in_threadpool(creation_db.list_versions, engine, user.id, entity_id)
    return {"items": [CreationEntityVersionReceipt(**item) for item in items]}


@router.post("/{plan_id}/entities/{entity_id}/versions/{version}/restore",
             response_model=CreationEntityReceipt, summary="回退实体到历史版本")
async def restore_entity_version(plan_id: int, entity_id: int, version: int,
                                 user: CurrentAccount, engine: Database):
    await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    entity = await run_in_threadpool(creation_db.get_entity, engine, user.id, entity_id)
    if not entity or entity["plan_id"] != plan_id:
        raise HTTPException(404, "实体草稿不存在")
    try:
        saved = await run_in_threadpool(
            creation_db.restore_version, engine, user.id, entity_id, version)
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    if not saved:
        raise HTTPException(404, "实体草稿不存在")
    return CreationEntityReceipt(**saved)


@router.get("/{plan_id}/entities/{entity_id}/messages", summary="读取实体讨论记录")
async def entity_messages(plan_id: int, entity_id: int, user: CurrentAccount, engine: Database):
    await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    entity = await run_in_threadpool(creation_db.get_entity, engine, user.id, entity_id)
    if not entity or entity["plan_id"] != plan_id:
        raise HTTPException(404, "实体草稿不存在")
    items = await run_in_threadpool(creation_db.list_messages, engine, user.id, entity_id)
    return {"items": [CreationMessageReceipt(**item) for item in items]}


@router.post("/{plan_id}/entities/{entity_id}/messages/tasks", status_code=202,
             summary="与实体讨论并可选修订草稿")
async def start_entity_discussion(plan_id: int, entity_id: int, payload: CreationMessageRequest,
                                  user: CurrentAccount, engine: Database):
    plan = await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    entity = await run_in_threadpool(creation_db.get_entity, engine, user.id, entity_id)
    if not entity or entity["plan_id"] != plan_id:
        raise HTTPException(404, "实体草稿不存在")
    if entity["locked"]:
        raise HTTPException(409, "实体已定稿，需先解锁再讨论修改")
    if entity["kind"] not in ENTITY_MODELS:
        raise HTTPException(422, "不支持的实体类型")
    seed = _require_seed(plan)
    factions = await run_in_threadpool(_factions, engine, user.id, plan_id)
    project = await run_in_threadpool(_project, engine, plan["project_id"], user.id)
    message = payload.message.strip()

    async def operation():
        await run_in_threadpool(
            creation_db.add_message, engine, user.id, plan_id, entity_id, "user", message)
        history = await run_in_threadpool(
            creation_db.list_messages, engine, user.id, entity_id)
        context = {"project": project, "world_seed": seed, "factions": factions,
                   "entity": entity, "messages": history, "creation_plan": plan,
                   "faction_structure_guide": faction_structure_guide(project.get("genre")),
                   "common_faction_names": common_faction_names(project.get("genre")),
                   "historical_name_sources": historical_name_sources(project.get("genre")),
                   "historical_name_suffixes": historical_name_suffixes(project.get("genre")),
                   **await _template_context(engine, user.id, plan)}
        emit_generation_event("status", message="正在结合草稿与讨论记录回答…")
        artifact = await _generate(agents.CREATION_ENTITY_DISCUSS, context, payload)
        reply = artifact.reply.strip()
        questions = [item.strip() for item in artifact.questions if item.strip()]
        content = reply + (("\n\n待确认：" + "；".join(questions)) if questions else "")
        await run_in_threadpool(
            creation_db.add_message, engine, user.id, plan_id, entity_id, "assistant", content)
        changed = False
        saved = entity
        if artifact.draft is not None:
            draft = artifact.model_dump(mode="json")["draft"]
            draft["name"] = entity["name"]
            draft = _validate_entity(entity["kind"], draft)
            saved = await run_in_threadpool(
                creation_db.save_entity_draft, engine, user.id, entity_id, draft, "discussion")
            changed = True
        return {"reply": reply, "questions": questions, "entity": saved, "changed": changed}

    return generation_jobs.store.start(
        account_id=user.id, key=f"creation-discuss:{entity_id}:{uuid4().hex}",
        kind="creation_entity_discuss", title=f"创作工作台 · 讨论{entity['name']}",
        project_id=plan["project_id"], resource_id=entity_id,
        request={"entity_id": entity_id, "message": message, "model": payload.model},
        operation=operation).summary()

@router.post("/{plan_id}/allocate/tasks", status_code=202, summary="把定稿实体分配到各卷")
async def start_allocation(plan_id: int, payload: CreationAllocationRequest,
                           user: CurrentAccount, engine: Database):
    plan = await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    seed = _require_seed(plan)
    factions = [item for item in await run_in_threadpool(
        _factions, engine, user.id, plan_id) if item["locked"]]
    characters = [item for item in await run_in_threadpool(
        creation_db.list_entities, engine, user.id, plan_id, "character") if item["locked"]]
    if not factions or not characters:
        raise HTTPException(409, "请先把至少一个势力和一个角色定稿，再生成剧情分配")
    ratio = payload.volume_ratio or plan.get("volume_ratio") or ""
    total = int(payload.total_word_count or plan.get("total_word_count") or 0)
    if not total:
        raise HTTPException(422, "请先设置全书总字数")
    count = len(parse_ratio(ratio)) or int(payload.volume_count or 3)
    try:
        budgets = [volume_budget(total, number, ratio, count) for number in range(1, count + 1)]
    except VolumeBudgetError as exc:
        raise HTTPException(422, str(exc)) from exc
    project = await run_in_threadpool(_project, engine, plan["project_id"], user.id)
    appearance_errors = character_appearance_errors(characters, count)
    if appearance_errors:
        raise HTTPException(409, "角色出场/铺垫规划不可用：" + "；".join(appearance_errors))

    async def operation():
        context = {
            "project": project, "world_seed": seed,
            "factions": [item["draft"] for item in factions],
            "characters": [item["draft"] for item in characters],
            "faction_names": [item["name"] for item in factions],
            "character_names": [item["name"] for item in characters],
            "budgets": budgets, "total_word_count": total,
            "volume_ratio": ratio, "volume_count": count,
            "creation_plan": plan,
        }
        emit_generation_event("status", message=f"正在把定稿实体分配到 {count} 卷…")
        artifact = await _generate(agents.CREATION_ALLOCATION, context, payload)
        errors = allocation_coverage_errors(
            artifact.model_dump(mode="json"), [item["name"] for item in factions],
            [item["name"] for item in characters])
        if errors:
            retry_payload = payload.model_copy(update={
                "instruction": (f"{payload.instruction}\n上一版分配未通过完整性校验："
                                f"{'；'.join(errors)}。每个定稿势力和角色必须至少进入一卷，"
                                "且不得使用未定稿实体；请重新输出完整分配。").strip()[:2000]})
            emit_generation_event("status", message=f"分配未覆盖全部定稿实体（{'；'.join(errors)}），正在重试一次…")
            artifact = await _generate(agents.CREATION_ALLOCATION, context, retry_payload)
            errors = allocation_coverage_errors(
                artifact.model_dump(mode="json"), [item["name"] for item in factions],
                [item["name"] for item in characters])
        if errors:
            raise HTTPException(502, "剧情分配未通过完整性校验：" + "；".join(errors))
        volumes = sorted(artifact.volumes, key=lambda item: item.volume_number)
        if [item.volume_number for item in volumes] != list(range(1, count + 1)):
            raise HTTPException(502, f"剧情分配返回的卷号不是 1—{count}，结果未保存，请重试")
        planned = []
        for item, budget in zip(volumes, budgets):
            planned.append(item.model_copy(update={
                "volume_number": budget["volume_number"],
                "word_budget": budget["budget"],
                "target_word_min": budget["min"],
                "target_word_max": budget["max"],
                "chapter_min": budget["chapter_min"],
                "chapter_max": budget["chapter_max"],
                "chapter_target": budget["chapter_target"],
            }))
        allocation = artifact.model_copy(update={"volumes": planned})
        saved = await run_in_threadpool(
            creation_db.save_allocation, engine, user.id, plan_id,
            allocation.model_dump(mode="json"), total, ratio)
        if not saved:
            raise HTTPException(404, "创作计划不存在")
        emit_generation_event("status", message=f"已生成 {count} 卷剧情分配。")
        return {"allocation": allocation.model_dump(mode="json"), "plan": saved}

    return generation_jobs.store.start(
        account_id=user.id, key=f"creation-allocation:{plan_id}:{uuid4().hex}",
        kind="creation_allocation", title="创作工作台 · 剧情分配",
        project_id=plan["project_id"], resource_id=plan_id,
        request={"plan_id": plan_id, "volume_count": count, "total_word_count": total,
                 "volume_ratio": ratio, "model": payload.model},
        operation=operation).summary()

async def _generate_volume_outline(plan: dict, allocation: dict, volume: dict,
                                   payload: WritingInput, user: CurrentAccount, engine: Database):
    from api.novel_writing_api import write_outline
    from api.writing_schemas import OutlineRequest

    brief = allocation_brief(volume)
    if len(str(brief)) > 28_000:
        raise HTTPException(422, "本卷简报过大，请精简分配内容")
    character_ids = await run_in_threadpool(
        _materialize_locked, engine, user.id, plan["project_id"], plan["id"])
    for cast in brief.get("must_cast") or []:
        if cast.get("name") in character_ids:
            cast["character_id"] = character_ids[cast["name"]]
    outline_payload = OutlineRequest(
        volume_number=int(volume.get("volume_number") or 1),
        volume_theme=str(volume.get("title") or "")[:500],
        total_word_count=int(plan.get("total_word_count") or 0),
        volume_ratio=str(plan.get("volume_ratio") or ""),
        volume_count=max(1, len(allocation.get("volumes") or [])),
        target_word_min=int(volume.get("target_word_min") or 0),
        target_word_max=int(volume.get("target_word_max") or 0),
        brief=brief,
        instruction=payload.instruction,
        model=payload.model,
        thinking=payload.thinking,
    )
    selected = await _template_context(engine, user.id, plan)
    plot_lines = [
        f"- {item.get('template_type') or '完整剧情'} / {item.get('name')}: "
        f"{str(item.get('summary') or '')[:300]}；节点："
        + "；".join(str(node.get('title') or '') for node in (item.get('nodes') or [])[:6])
        for item in (selected.get("plot_templates") or [])[:4]
    ]
    if plot_lines:
        outline_payload.instruction = (
            f"{outline_payload.instruction}\n\n【参考剧情模板】只借结构与节点功能，不照搬专名：\n"
            + "\n".join(plot_lines)).strip()[:6000]
    emit_generation_event("status", message=f"正在按剧情分配生成第 {outline_payload.volume_number} 卷大纲…")
    return await write_outline(plan["project_id"], outline_payload, user, engine)


@router.post("/{plan_id}/volumes/{volume_number}/outline/tasks", status_code=202,
             summary="按剧情分配生成某一卷大纲")
async def start_volume_outline(plan_id: int, volume_number: int, payload: WritingInput,
                               user: CurrentAccount, engine: Database):
    plan = await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    allocation = plan.get("allocation") or {}
    volumes = [item for item in (allocation.get("volumes") or [])
               if int(item.get("volume_number") or 0) == int(volume_number)]
    if not volumes:
        raise HTTPException(409, "还没有对应卷的剧情分配，请先生成剧情分配")
    volume = volumes[0]
    brief = allocation_brief(volume)
    if len(str(brief)) > 28_000:
        raise HTTPException(422, "本卷简报过大，请精简分配内容")

    async def operation():
        return await _generate_volume_outline(plan, allocation, volume, payload, user, engine)

    return generation_jobs.store.start(
        account_id=user.id, key=f"creation-outline:{plan_id}:{volume_number}:{uuid4().hex}",
        kind="creation_outline", title=f"创作工作台 · 第 {volume_number} 卷大纲",
        project_id=plan["project_id"], resource_id=plan_id,
        request={"plan_id": plan_id, "volume_number": volume_number,
                 "instruction": payload.instruction, "model": payload.model},
        operation=operation).summary()

@router.post("/{plan_id}/outlines/tasks", status_code=202, summary="一键生成全部分卷大纲")
async def start_all_volume_outlines(plan_id: int, payload: WritingInput,
                                    user: CurrentAccount, engine: Database):
    plan = await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    allocation = plan.get("allocation") or {}
    volumes = sorted(allocation.get("volumes") or [],
                     key=lambda item: int(item.get("volume_number") or 0))
    if not volumes:
        raise HTTPException(409, "还没有剧情分配，请先生成剧情分配")

    async def operation():
        items, failed = [], []
        for volume in volumes:
            number = int(volume.get("volume_number") or 0)
            try:
                receipt = await batch_jobs.run_child(
                    account_id=user.id, kind="creation_outline",
                    title=f"创作工作台 · 第 {number} 卷大纲",
                    project_id=plan["project_id"], resource_id=plan_id,
                    operation=lambda v=volume: _generate_volume_outline(
                        plan, allocation, v, payload, user, engine),
                )
                items.append({"volume_number": number, "receipt": receipt})
            except Exception as exc:
                detail = exc.detail if isinstance(exc, HTTPException) else "生成失败"
                failed.append({"volume_number": number, "message": str(detail)[:300]})
        return {"items": items, "failed": failed}

    return generation_jobs.store.start(
        account_id=user.id, key=f"creation-outline-batch:{plan_id}:{uuid4().hex}",
        kind="creation_outline_batch", title="创作工作台 · 全部分卷大纲",
        project_id=plan["project_id"], resource_id=plan_id,
        request={"plan_id": plan_id, "instruction": payload.instruction, "model": payload.model},
        operation=operation).summary()


@router.post("/{plan_id}/calibrate/tasks", status_code=202, summary="用前10章正文校准后续卷")
async def start_calibration(plan_id: int, payload: CreationCalibrationRequest,
                            user: CurrentAccount, engine: Database):
    plan = await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    allocation = plan.get("allocation") or {}
    volumes = allocation.get("volumes") or []
    if not volumes:
        raise HTTPException(409, "还没有剧情分配，无法校准")
    project_id = plan["project_id"]
    project = await run_in_threadpool(_project, engine, project_id, user.id)
    chapter, outline_volume = tables["novel_chapter"], tables["novel_outline_volume"]
    with transaction(engine) as connection:
        rows = connection.execute(select(
            chapter.c.chapter_number, chapter.c.title, chapter.c.summary,
            chapter.c.actual_summary, chapter.c.word_count, chapter.c.content,
            outline_volume.c.volume_number,
        ).join(outline_volume, chapter.c.volume_id == outline_volume.c.id, isouter=True).where(
            chapter.c.project_id == project_id,
            chapter.c.chapter_number <= int(payload.chapter_limit),
        ).order_by(chapter.c.chapter_number).limit(int(payload.chapter_limit))).mappings().all()
    if not rows:
        raise HTTPException(409, "前 10 章还没有已写正文，无法校准")
    chapters = [{
        "chapter_number": row["chapter_number"], "title": row["title"],
        "volume_number": row["volume_number"] or 1,
        "summary": str(row["actual_summary"] or row["summary"] or "")[:1500],
        "excerpt": str(row["content"] or "")[:1200],
        "words": int(row["word_count"] or 0),
    } for row in rows]
    current_volume = int(chapters[0]["volume_number"] or 1)
    future_volumes = [item for item in volumes
                      if int(item.get("volume_number") or 0) > current_volume]

    async def operation():
        context = {"project": project, "world_seed": plan.get("world_seed"),
                   "allocation": allocation, "chapters": chapters,
                   "current_volume": current_volume, "future_volumes": future_volumes,
                   "creation_plan": plan}
        emit_generation_event("status", message="正在对照前 10 章正文与剧情分配…")
        artifact = await _generate(agents.CREATION_CALIBRATION, context, payload)
        updated = dict(allocation)
        planned_volumes = []
        for volume in volumes:
            planned_volumes.append(dict(volume))
        by_number = {int(item.get("volume_number") or 0): item for item in planned_volumes}
        applied = []
        for adjustment in artifact.adjustments:
            target = by_number.get(adjustment.volume_number)
            if not target or adjustment.volume_number <= current_volume:
                continue
            for field in ("goal", "main_conflict", "climax", "ending_hook"):
                value = getattr(adjustment, field)
                if value.strip():
                    target[field] = value.strip()
            target["calibration_note"] = adjustment.reason
            applied.append(adjustment.volume_number)
        updated["volumes"] = planned_volumes
        report = artifact.model_dump(mode="json")
        updated["calibration"] = report
        saved = await run_in_threadpool(
            creation_db.save_allocation, engine, user.id, plan_id, updated,
            int(plan.get("total_word_count") or 0), str(plan.get("volume_ratio") or ""),
            stage="calibrate")
        if not saved:
            raise HTTPException(404, "创作计划不存在")
        try:
            ledger = await run_in_threadpool(
                build_ledger, engine, project_id, current_volume + 1)
            ledger["calibration"] = report
            ledger["actual_chapters"] = chapters
            await run_in_threadpool(
                save_ledger_snapshot, engine, project_id, current_volume + 1, ledger)
        except Exception:
            emit_generation_event("status", message="校准已保存，但台账回写失败；可稍后重试。")
        emit_generation_event("status", message=f"校准完成，已调整 {len(set(applied))} 个后续卷。")
        return {"calibration": report, "applied_volumes": sorted(set(applied)), "plan": saved}

    return generation_jobs.store.start(
        account_id=user.id, key=f"creation-calibration:{plan_id}:{uuid4().hex}",
        kind="creation_calibration", title="创作工作台 · 前10章校准",
        project_id=project_id, resource_id=plan_id,
        request={"plan_id": plan_id, "chapter_limit": payload.chapter_limit,
                 "model": payload.model},
        operation=operation).summary()

SEED_FIELD_LABELS = {
    "core_concept": "核心概念", "era": "时代与地理", "tone": "故事基调",
    "rules": "硬规则", "power_system": "力量体系、代价与限制",
    "constraints": "世界禁区/稀缺条件", "taboo": "最不能触碰的禁忌",
    "hook": "开篇钩子", "summary": "一句话总览",
}


@router.post("/{plan_id}/world-seed/options", summary="生成世界观种子的 3—4 个候选")
async def generate_seed_options(plan_id: int, payload: CreationSeedOptionRequest,
                                user: CurrentAccount, engine: Database):
    plan = await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    project = await run_in_threadpool(_project, engine, plan["project_id"], user.id)
    context = {
        "project": project,
        "seed": payload.seed,
        "field": payload.field,
        "field_label": SEED_FIELD_LABELS[payload.field],
        "count": payload.count,
        "creation_plan": plan,
    }
    artifact = await _generate(agents.CREATION_SEED_OPTIONS, context, payload)
    return {"options": artifact.options[:payload.count]}

@router.post("/{plan_id}/continuation/options", summary="根据上一卷生成承上启下的下一卷方向")
async def continuation_options(plan_id: int, payload: WritingInput, user: CurrentAccount,
                               engine: Database):
    plan = await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    project_id = plan["project_id"]
    project = await run_in_threadpool(_project, engine, project_id, user.id)
    outline, volume, beat, chapter = (tables["novel_outline"], tables["novel_outline_volume"],
                                      tables["novel_plot_beat"], tables["novel_chapter"])
    with transaction(engine) as connection:
        latest = connection.execute(select(outline.c.id, outline.c.version_no).where(
            outline.c.project_id == project_id).order_by(
            outline.c.version_no.desc()).limit(1)).mappings().first()
        if not latest:
            raise HTTPException(409, "还没有已有大纲，不能生成续接方向")
        previous = connection.execute(select(volume).where(
            volume.c.outline_id == latest["id"]).order_by(
            volume.c.volume_number.desc()).limit(1)).mappings().first()
        if not previous:
            raise HTTPException(409, "还没有已生成的分卷，不能生成续接方向")
        beats = connection.execute(select(beat.c.title, beat.c.summary).where(
            beat.c.volume_id == previous["id"]).order_by(beat.c.sort_order)).mappings().all()
        chapters = connection.execute(select(
            chapter.c.chapter_number, chapter.c.title, chapter.c.actual_summary, chapter.c.summary,
        ).where(chapter.c.volume_id == previous["id"]).order_by(
            chapter.c.chapter_number.desc()).limit(5)).mappings().all()
    previous_payload = {
        "volume_number": int(previous["volume_number"]),
        "title": previous["title"],
        "summary": str(previous["summary"] or "")[:2000],
        "main_conflict": str(previous["main_conflict"] or "")[:2000],
        "ending_hook": str(previous["ending_hook"] or "")[:1000],
        "beats": [{"title": row["title"], "summary": str(row["summary"] or "")[:1000]}
                  for row in beats],
        "chapters": [{"chapter_number": row["chapter_number"], "title": row["title"],
                      "summary": str(row["actual_summary"] or row["summary"] or "")[:1500]}
                     for row in reversed(chapters)],
    }
    context = {"project": project, "previous": previous_payload,
               "creation_plan": plan}
    artifact = await _generate(agents.CREATION_CONTINUATION, context, payload)
    return {"previous": previous_payload,
            "options": [item.model_dump(mode="json") for item in artifact.options]}
