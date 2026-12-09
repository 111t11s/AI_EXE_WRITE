"""P1 大纲规划接口：台账、方向候选、阶段骨架、规划简报。

这里的调用都是同步小请求；真正的大纲生成仍走 `/writing/projects/{id}/outline/tasks`。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from agents import writing_agents as agents
from api import generation_jobs
from api.account_api import CurrentAccount
from api.database import transaction
from api.novel_crud_api import Database
from api.novel_tables import tables
from api.novel_writing_api import create_characters, generate, task_project
from api.novel_writing_store import next_volume_number
from api.outline_plan import (brief_plot_progression, build_ledger, cast_context, cleanup_unbound_cast,
                              compose_brief, delete_plan_draft, expand_cast_slots, load_ledger_snapshot,
                              load_plan_brief, load_plan_draft, match_unbound_cast_slots, merge_must_cast,
                              outline_plan_metrics, save_cast_factions, save_ledger_snapshot,
                              save_plan_draft, unbound_cast_characters, update_plan_brief)
from api.ownership import require_resource
from api.writing_schemas import SupportingCharacterRequest, WritingInput

router = APIRouter(prefix="/writing", tags=["大纲规划"])


class PlanDraftRequest(BaseModel):
    volume_number: int = Field(default=0, ge=0, le=1000)
    stage: str = Field(default="direction", max_length=20)
    state: dict[str, object] = Field(default_factory=dict)


class OutlinePlanRequest(WritingInput):
    volume_number: int = Field(default=0, ge=0, le=1000)
    target_word_min: int = Field(default=0, ge=0, le=10_000_000)
    target_word_max: int = Field(default=0, ge=0, le=10_000_000)
    custom_text: str = Field(default="", max_length=3000)
    rejected: list[str] = Field(default_factory=list, max_length=5)
    direction: dict[str, object] | None = None
    skeleton: dict[str, object] | None = None
    requirements: dict[str, object] | None = None
    must_events: list[str] | None = None
    must_not: list[str] | None = None
    plant: list[dict[str, object]] | None = None
    must_cast: list[dict[str, object]] | None = None
    consume_foreshadow_ids: list[int] = Field(default_factory=list, max_length=20)


async def _target_volume(engine, project_id: int, requested: int) -> int:
    if requested:
        return int(requested)
    return max(1, int(await run_in_threadpool(next_volume_number, engine, project_id)))


async def _ledger(engine, project_id: int, volume_number: int) -> dict:
    return await run_in_threadpool(build_ledger, engine, project_id, volume_number)


async def _remember_ledger(engine, project_id: int, volume_number: int, ledger: dict) -> None:
    await run_in_threadpool(save_ledger_snapshot, engine, project_id, volume_number, ledger)


def _plan_request(payload: OutlinePlanRequest, volume_number: int) -> dict:
    return {
        "volume_number": volume_number,
        "target_word_min": payload.target_word_min,
        "target_word_max": payload.target_word_max,
        "custom_text": payload.custom_text,
        "rejected": payload.rejected,
    }


@router.get("/projects/{project_id}/outline-plan/ledger", summary="读取上一卷台账")
async def outline_plan_ledger(project_id: int, user: CurrentAccount, engine: Database,
                              volume_number: int = Query(default=0, ge=0, le=1000)):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    number = await _target_volume(engine, project_id, volume_number)
    ledger = await _ledger(engine, project_id, number)
    snapshot = await run_in_threadpool(load_ledger_snapshot, engine, project_id, number)
    return {"volume_number": number, "ledger": ledger, "snapshot": snapshot}


@router.get("/projects/{project_id}/outline-plan/metrics", summary="大纲规划质量统计")
async def outline_plan_metrics_api(project_id: int, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    metrics = await run_in_threadpool(outline_plan_metrics, engine, project_id)
    return {"metrics": metrics}


@router.get("/projects/{project_id}/outline-plan/draft", summary="读取规划草稿")
async def get_plan_draft(project_id: int, user: CurrentAccount, engine: Database,
                         volume_number: int = Query(default=0, ge=0, le=1000)):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    number = await _target_volume(engine, project_id, volume_number)
    draft = await run_in_threadpool(load_plan_draft, engine, project_id, number)
    return {"volume_number": number, "draft": draft}


@router.put("/projects/{project_id}/outline-plan/draft", summary="保存规划草稿")
async def put_plan_draft(project_id: int, payload: PlanDraftRequest,
                         user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    number = await _target_volume(engine, project_id, payload.volume_number)
    stage = payload.stage if payload.stage in {"direction", "skeleton", "requirements", "brief", "done"} \
        else "direction"
    saved = await run_in_threadpool(save_plan_draft, engine, project_id, number, stage, payload.state)
    return {"volume_number": number, "saved": saved, "stage": stage}


@router.delete("/projects/{project_id}/outline-plan/draft", summary="删除规划草稿")
async def remove_plan_draft(project_id: int, user: CurrentAccount, engine: Database,
                            volume_number: int = Query(default=0, ge=0, le=1000)):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    number = await _target_volume(engine, project_id, volume_number)
    removed = await run_in_threadpool(delete_plan_draft, engine, project_id, number)
    return {"volume_number": number, "removed": removed}


async def run_directions(project_id: int, payload: OutlinePlanRequest, user: CurrentAccount, engine,
                         regenerate: bool = False) -> dict:
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    if regenerate and not payload.custom_text.strip() and not payload.rejected:
        raise HTTPException(422, "请填写自定义补充，或标记不满意的候选")
    number = await _target_volume(engine, project_id, payload.volume_number)
    ledger = await _ledger(engine, project_id, number)
    await _remember_ledger(engine, project_id, number, ledger)
    context = {
        "ledger": ledger, "project": ledger["project"], "style": ledger["style"],
        "world": ledger["world"], "request": _plan_request(payload, number),
    }
    if regenerate:
        context["mode"] = "regenerate"
    result = await generate(agents.OUTLINE_DIRECTOR, context, payload)
    return {"volume_number": number, "digest": result.digest,
            "candidates": [candidate.model_dump() for candidate in result.candidates],
            "plan": {"volume_number": number, "stage": "direction", "target_word_min": payload.target_word_min, "target_word_max": payload.target_word_max}}


async def run_adopt(project_id: int, payload: OutlinePlanRequest, user: CurrentAccount, engine) -> dict:
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    if not payload.custom_text.strip():
        raise HTTPException(422, "请填写自定义方向")
    number = await _target_volume(engine, project_id, payload.volume_number)
    ledger = await _ledger(engine, project_id, number)
    context = {"ledger": ledger, "request": {"custom_text": payload.custom_text.strip(), "volume_number": number}}
    result = await generate(agents.OUTLINE_DIRECTION_ADOPT, context, payload)
    return {"volume_number": number, "direction": result.model_dump(),
            "plan": {"volume_number": number, "stage": "direction", "target_word_min": payload.target_word_min, "target_word_max": payload.target_word_max}}


async def run_skeleton(project_id: int, payload: OutlinePlanRequest, user: CurrentAccount, engine) -> dict:
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    direction = payload.direction or {}
    if not direction.get("headline") or not direction.get("main_conflict"):
        raise HTTPException(422, "缺少本卷方向，请先选择或确认一个方向")
    number = await _target_volume(engine, project_id, payload.volume_number)
    ledger = await _ledger(engine, project_id, number)
    context = {
        "ledger": ledger, "direction": direction,
        "request": {"volume_number": number, "instruction": payload.instruction,
                    "feedback": payload.custom_text},
    }
    result = await generate(agents.OUTLINE_SKELETON, context, payload)
    return {"volume_number": number, "skeleton": result.model_dump(), "direction": direction,
            "plan": {"volume_number": number, "stage": "skeleton", "target_word_min": payload.target_word_min, "target_word_max": payload.target_word_max}}


async def run_requirements(project_id: int, payload: OutlinePlanRequest, user: CurrentAccount, engine) -> dict:
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    direction = payload.direction or {}
    skeleton = payload.skeleton or {}
    if not skeleton.get("stages"):
        raise HTTPException(422, "缺少阶段骨架，无法列出角色与势力需求")
    number = await _target_volume(engine, project_id, payload.volume_number)
    ledger = await _ledger(engine, project_id, number)
    context = {
        "ledger": ledger, "direction": direction, "skeleton": skeleton,
        "request": {"volume_number": number, "instruction": payload.instruction},
    }
    result = await generate(agents.OUTLINE_REQUIREMENTS, context, payload)
    return {"volume_number": number, "requirements": result.model_dump(),
            "direction": direction, "skeleton": skeleton,
            "plan": {"volume_number": number, "stage": "requirements", "target_word_min": payload.target_word_min, "target_word_max": payload.target_word_max}}


async def run_brief(project_id: int, payload: OutlinePlanRequest, user: CurrentAccount, engine) -> dict:
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    direction = payload.direction or {}
    skeleton = payload.skeleton or {}
    if not direction or not skeleton.get("stages"):
        raise HTTPException(422, "缺少方向或阶段骨架，无法生成简报")
    number = await _target_volume(engine, project_id, payload.volume_number)
    brief = compose_brief(
        volume_number=number, direction=direction, skeleton=skeleton,
        word_range=(payload.target_word_min, payload.target_word_max),
        must_events=payload.must_events, must_not=payload.must_not,
        consume_foreshadow_ids=payload.consume_foreshadow_ids,
        requirements=payload.requirements,
        plant=payload.plant,
    )
    if payload.must_cast:
        brief["must_cast"] = payload.must_cast[:8]
    return {"volume_number": number, "brief": brief, "plot_progression": brief_plot_progression(brief),
            "direction": direction, "skeleton": skeleton, "requirements": payload.requirements or {},
            "must_cast": payload.must_cast or [],
            "plan": {"volume_number": number, "stage": "brief",
                     "target_word_min": payload.target_word_min,
                     "target_word_max": payload.target_word_max}}


@router.post("/projects/{project_id}/outline-plan/directions", summary="生成本卷方向候选")
async def outline_plan_directions(project_id: int, payload: OutlinePlanRequest,
                                  user: CurrentAccount, engine: Database):
    return await run_directions(project_id, payload, user, engine)


@router.post("/projects/{project_id}/outline-plan/directions/regenerate",
             summary="按自定义补充重新生成方向候选")
async def outline_plan_regenerate(project_id: int, payload: OutlinePlanRequest,
                                  user: CurrentAccount, engine: Database):
    return await run_directions(project_id, payload, user, engine, regenerate=True)


@router.post("/projects/{project_id}/outline-plan/directions/adopt",
             summary="把用户自定义方向整理成候选")
async def outline_plan_adopt(project_id: int, payload: OutlinePlanRequest,
                             user: CurrentAccount, engine: Database):
    return await run_adopt(project_id, payload, user, engine)


@router.post("/projects/{project_id}/outline-plan/skeleton", summary="把选定方向拆成阶段骨架")
async def outline_plan_skeleton(project_id: int, payload: OutlinePlanRequest,
                                user: CurrentAccount, engine: Database):
    return await run_skeleton(project_id, payload, user, engine)


@router.post("/projects/{project_id}/outline-plan/requirements",
             summary="按骨架列出本卷角色与势力需求")
async def outline_plan_requirements(project_id: int, payload: OutlinePlanRequest,
                                    user: CurrentAccount, engine: Database):
    return await run_requirements(project_id, payload, user, engine)


@router.post("/projects/{project_id}/outline-plan/brief", summary="汇总并返回规划简报")
async def outline_plan_brief(project_id: int, payload: OutlinePlanRequest,
                             user: CurrentAccount, engine: Database):
    return await run_brief(project_id, payload, user, engine)


@router.post("/projects/{project_id}/outline-plan/directions/tasks", status_code=202,
             summary="生成本卷方向候选（任务）")
async def start_directions(project_id: int, payload: OutlinePlanRequest,
                           user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    return generation_jobs.store.start(
        account_id=user.id, kind="outline_directions",
        key=f"outline-directions:{project_id}:{payload.volume_number}",
        title="规划本卷 · 方向", project_id=project_id, resource_id=project_id, request=payload.model_dump(),
        operation=lambda: run_directions(project_id, payload, user, engine)).summary()


@router.post("/projects/{project_id}/outline-plan/directions/regenerate/tasks", status_code=202,
             summary="按补充重新生成方向候选（任务）")
async def start_regenerate(project_id: int, payload: OutlinePlanRequest,
                           user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    return generation_jobs.store.start(
        account_id=user.id, kind="outline_directions",
        key=f"outline-directions:{project_id}:{payload.volume_number}",
        title="规划本卷 · 方向重生成", project_id=project_id, resource_id=project_id, request=payload.model_dump(),
        operation=lambda: run_directions(project_id, payload, user, engine, regenerate=True)).summary()


@router.post("/projects/{project_id}/outline-plan/directions/adopt/tasks", status_code=202,
             summary="把自定义方向整理成候选（任务）")
async def start_adopt(project_id: int, payload: OutlinePlanRequest,
                      user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    return generation_jobs.store.start(
        account_id=user.id, kind="outline_adopt",
        key=f"outline-adopt:{project_id}:{payload.volume_number}",
        title="规划本卷 · 自定义方向", project_id=project_id, resource_id=project_id, request=payload.model_dump(),
        operation=lambda: run_adopt(project_id, payload, user, engine)).summary()


@router.post("/projects/{project_id}/outline-plan/skeleton/tasks", status_code=202,
             summary="把选定方向拆成阶段骨架（任务）")
async def start_skeleton(project_id: int, payload: OutlinePlanRequest,
                         user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    return generation_jobs.store.start(
        account_id=user.id, kind="outline_skeleton",
        key=f"outline-skeleton:{project_id}:{payload.volume_number}",
        title="规划本卷 · 骨架", project_id=project_id, resource_id=project_id, request=payload.model_dump(),
        operation=lambda: run_skeleton(project_id, payload, user, engine)).summary()


@router.post("/projects/{project_id}/outline-plan/requirements/tasks", status_code=202,
             summary="按骨架列出角色与势力需求（任务）")
async def start_requirements(project_id: int, payload: OutlinePlanRequest,
                             user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    return generation_jobs.store.start(
        account_id=user.id, kind="outline_requirements",
        key=f"outline-requirements:{project_id}:{payload.volume_number}",
        title="规划本卷 · 需求单", project_id=project_id, resource_id=project_id, request=payload.model_dump(),
        operation=lambda: run_requirements(project_id, payload, user, engine)).summary()


@router.post("/projects/{project_id}/outline-plan/brief/tasks", status_code=202,
             summary="汇总规划简报（任务）")
async def start_brief(project_id: int, payload: OutlinePlanRequest,
                      user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    return generation_jobs.store.start(
        account_id=user.id, kind="outline_brief",
        key=f"outline-brief:{project_id}:{payload.volume_number}",
        title="规划本卷 · 简报", project_id=project_id, resource_id=project_id, request=payload.model_dump(),
        operation=lambda: run_brief(project_id, payload, user, engine)).summary()


class CastTaskRequest(WritingInput):
    """按分卷简报补全势力/角色；请求体只承载模型与思考开关。"""


class PrecastFactionsRequest(WritingInput):
    requirements: list[dict[str, object]] = Field(default_factory=list, max_length=6)


class PrecastCharactersRequest(WritingInput):
    cast_requirements: list[dict[str, object]] = Field(default_factory=list, max_length=8)
    faction_names: list[str] = Field(default_factory=list, max_length=20)


def _character_rows(engine, project_id: int, character_ids: list[int]) -> list[dict]:
    if not character_ids:
        return []
    with transaction(engine) as connection:
        rows = connection.execute(select(
            tables["novel_character"].c.id, tables["novel_character"].c.name,
            tables["novel_character"].c.role).where(
            tables["novel_character"].c.project_id == project_id,
            tables["novel_character"].c.id.in_(character_ids))).mappings().all()
    return [{"character_id": row["id"], "name": row["name"], "role": row["role"]} for row in rows]


@router.get("/projects/{project_id}/outline-plan/cast/unbound",
            summary="列出未接入任何分卷的预生成角色")
async def list_unbound_cast(project_id: int, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    rows = await run_in_threadpool(unbound_cast_characters, engine, project_id)
    return {"characters": rows}


@router.post("/projects/{project_id}/outline-plan/cast/cleanup",
             summary="清理未接入任何分卷的预生成角色")
async def cleanup_cast(project_id: int, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    deleted = await run_in_threadpool(cleanup_unbound_cast, engine, project_id)
    return {"deleted": deleted}


@router.post("/projects/{project_id}/outline-plan/cast/factions/tasks", status_code=202,
             summary="大纲生成前先补本卷新势力")
async def start_precast_factions(project_id: int, payload: PrecastFactionsRequest,
                                 user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)

    async def operation():
        needs = [item for item in payload.requirements
                 if isinstance(item, dict) and item.get("mode") == "new"]
        if not needs:
            return {"created": [], "skipped": [], "message": "本卷没有新建势力需求"}
        context = await run_in_threadpool(cast_context, engine, project_id)
        if context.get("world_id") is None:
            raise HTTPException(409, "请先为项目设置唯一的当前世界观")
        context["requirements"] = needs
        artifact = await generate(agents.FACTION_DESIGNER, context, payload)
        return await run_in_threadpool(save_cast_factions, engine, context["world_id"], needs, artifact)

    return generation_jobs.store.start(
        account_id=user.id, key=f"precast-factions:{project_id}", kind="cast_factions",
        title="按简报生成本卷势力", project_id=project_id, resource_id=project_id, request=payload.model_dump(),
        operation=operation).summary()


@router.post("/projects/{project_id}/outline-plan/cast/characters/tasks", status_code=202,
             summary="大纲生成前先按需求单生成角色")
async def start_precast_characters(project_id: int, payload: PrecastCharactersRequest,
                                   user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)

    async def operation():
        slots = expand_cast_slots(payload.cast_requirements)
        if not slots:
            return {"must_cast": [], "characters": [], "message": "本卷没有角色需求"}
        unbound = await run_in_threadpool(unbound_cast_characters, engine, project_id)
        matched = match_unbound_cast_slots(unbound, slots)
        reused = [entry for entry in matched if entry]
        remaining = [slot for slot, entry in zip(slots, matched) if entry is None]
        if not remaining:
            characters = [{"character_id": item["character_id"], "name": item["name"],
                           "role": item["role"]} for item in reused]
            return {"reused": True, "reused_count": len(reused),
                    "characters": characters, "must_cast": reused,
                    "message": f"已复用 {len(reused)} 位未接入本卷的预生成角色"}
        context = await run_in_threadpool(cast_context, engine, project_id)
        allowed = [item.get("name") for item in context.get("existing_factions") or []]
        allowed += [name for name in payload.faction_names if name]
        request = SupportingCharacterRequest(
            supporting_count=len(remaining), requirements=remaining,
            faction_names=[name for name in allowed if name],
            model=payload.model, thinking=payload.thinking)
        receipt = await create_characters(project_id, None, request, user, engine)
        rows = await run_in_threadpool(_character_rows, engine, project_id, receipt.character_ids)
        by_id = {row["character_id"]: row for row in rows}
        generated = []
        for character_id, slot in zip(receipt.character_ids, remaining):
            row = by_id.get(character_id) or {}
            generated.append({
                "character_id": int(character_id), "name": row.get("name", ""),
                "role": slot["slot"], "stages": slot.get("stages") or [],
                "scenes": f"{slot['slot']}：{slot.get('function') or '本卷出场'}",
            })
        queue = list(generated)
        must_cast = [entry if entry else queue.pop(0) for entry in matched]
        characters = await run_in_threadpool(_character_rows, engine, project_id,
                                             [int(item["character_id"]) for item in must_cast])
        return {"reused": bool(reused), "reused_count": len(reused),
                "generated_count": len(generated), "characters": characters, "must_cast": must_cast}

    return generation_jobs.store.start(
        account_id=user.id, key=f"precast-characters:{project_id}", kind="cast_characters",
        title="按简报预生成角色", project_id=project_id, resource_id=project_id, request=payload.model_dump(),
        operation=operation).summary()


def _volume_row(engine, volume_id: int) -> dict:
    with transaction(engine) as connection:
        return dict(connection.execute(select(tables["novel_outline_volume"]).where(
            tables["novel_outline_volume"].c.id == volume_id)).mappings().one())


@router.post("/volumes/{volume_id}/cast/factions/tasks", status_code=202,
             summary="按分卷简报生成需求里的新势力")
async def start_cast_factions(volume_id: int, payload: CastTaskRequest,
                              user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_outline_volume", volume_id, user.id)
    project_id = await run_in_threadpool(task_project, engine, "novel_outline_volume", volume_id, user.id)

    async def operation():
        brief = await run_in_threadpool(load_plan_brief, engine, volume_id)
        needs = [item for item in (brief.get("faction_requirements") or [])
                 if isinstance(item, dict) and item.get("mode") == "new"]
        if not needs:
            return {"created": [], "skipped": [], "message": "本卷没有新建势力需求"}
        context = await run_in_threadpool(cast_context, engine, project_id)
        if context.get("world_id") is None:
            raise HTTPException(409, "请先为项目设置唯一的当前世界观")
        context["requirements"] = needs
        artifact = await generate(agents.FACTION_DESIGNER, context, payload)
        return await run_in_threadpool(save_cast_factions, engine, context["world_id"], needs, artifact)

    return generation_jobs.store.start(
        account_id=user.id, key=f"cast-factions:{volume_id}", kind="cast_factions",
        title="按简报生成本卷势力", project_id=project_id, resource_id=volume_id,
        operation=operation).summary()


@router.post("/volumes/{volume_id}/cast/characters/tasks", status_code=202,
             summary="按分卷简报生成角色并写入本卷分配")
async def start_cast_characters(volume_id: int, payload: CastTaskRequest,
                                user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_outline_volume", volume_id, user.id)
    project_id = await run_in_threadpool(task_project, engine, "novel_outline_volume", volume_id, user.id)

    async def operation():
        brief = await run_in_threadpool(load_plan_brief, engine, volume_id)
        if brief.get("must_cast"):
            return {"must_cast": brief["must_cast"], "message": "本卷角色已按简报生成"}
        slots = expand_cast_slots(brief.get("cast_requirements"))
        if not slots:
            return {"must_cast": [], "message": "本卷没有角色需求"}
        volume = await run_in_threadpool(_volume_row, engine, volume_id)
        outline_id = volume["outline_id"]
        context = await run_in_threadpool(cast_context, engine, project_id)
        allowed = [item.get("name") for item in context.get("existing_factions") or []]
        allowed += [item.get("name") for item in (brief.get("faction_requirements") or [])
                    if isinstance(item, dict) and item.get("name")]
        request = SupportingCharacterRequest(
            volume_id=volume_id, outline_id=outline_id, supporting_count=len(slots),
            requirements=slots, faction_names=[name for name in allowed if name],
            model=payload.model, thinking=payload.thinking)
        receipt = await create_characters(project_id, outline_id, request, user, engine)
        must_cast = merge_must_cast(slots, receipt.character_ids)
        await run_in_threadpool(update_plan_brief, engine, volume_id, must_cast=must_cast)
        return {"receipt": receipt.model_dump(mode="json"), "must_cast": must_cast}

    return generation_jobs.store.start(
        account_id=user.id, key=f"cast-characters:{volume_id}", kind="cast_characters",
        title="按简报生成本卷角色", project_id=project_id, resource_id=volume_id,
        operation=operation).summary()
