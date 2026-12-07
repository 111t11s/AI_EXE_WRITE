"""P1 大纲规划接口：台账、方向候选、阶段骨架、规划简报。

这里的调用都是同步小请求；真正的大纲生成仍走 `/writing/projects/{id}/outline/tasks`。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from agents import writing_agents as agents
from api.account_api import CurrentAccount
from api.novel_crud_api import Database
from api.novel_writing_api import generate
from api.novel_writing_store import next_volume_number
from api.outline_plan import brief_plot_progression, build_ledger, compose_brief
from api.ownership import require_resource
from api.writing_schemas import WritingInput

router = APIRouter(prefix="/writing", tags=["大纲规划"])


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
    consume_foreshadow_ids: list[int] = Field(default_factory=list, max_length=20)


async def _target_volume(engine, project_id: int, requested: int) -> int:
    if requested:
        return int(requested)
    return max(1, int(await run_in_threadpool(next_volume_number, engine, project_id)))


async def _ledger(engine, project_id: int, volume_number: int) -> dict:
    return await run_in_threadpool(build_ledger, engine, project_id, volume_number)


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
    return {"volume_number": number, "ledger": ledger}


@router.post("/projects/{project_id}/outline-plan/directions", summary="生成本卷方向候选")
async def outline_plan_directions(project_id: int, payload: OutlinePlanRequest,
                                  user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    number = await _target_volume(engine, project_id, payload.volume_number)
    ledger = await _ledger(engine, project_id, number)
    context = {
        "ledger": ledger, "project": ledger["project"], "style": ledger["style"],
        "world": ledger["world"], "request": _plan_request(payload, number),
    }
    result = await generate(agents.OUTLINE_DIRECTOR, context, payload)
    return {"volume_number": number, "digest": result.digest,
            "candidates": [candidate.model_dump() for candidate in result.candidates]}


@router.post("/projects/{project_id}/outline-plan/directions/regenerate",
             summary="按自定义补充重新生成方向候选")
async def outline_plan_regenerate(project_id: int, payload: OutlinePlanRequest,
                                  user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    if not payload.custom_text.strip() and not payload.rejected:
        raise HTTPException(422, "请填写自定义补充，或标记不满意的候选")
    number = await _target_volume(engine, project_id, payload.volume_number)
    ledger = await _ledger(engine, project_id, number)
    context = {
        "ledger": ledger, "project": ledger["project"], "style": ledger["style"],
        "world": ledger["world"], "request": _plan_request(payload, number),
        "mode": "regenerate",
    }
    result = await generate(agents.OUTLINE_DIRECTOR, context, payload)
    return {"volume_number": number, "digest": result.digest,
            "candidates": [candidate.model_dump() for candidate in result.candidates]}


@router.post("/projects/{project_id}/outline-plan/directions/adopt",
             summary="把用户自定义方向整理成候选")
async def outline_plan_adopt(project_id: int, payload: OutlinePlanRequest,
                             user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    if not payload.custom_text.strip():
        raise HTTPException(422, "请填写自定义方向")
    number = await _target_volume(engine, project_id, payload.volume_number)
    ledger = await _ledger(engine, project_id, number)
    context = {"ledger": ledger, "request": {"custom_text": payload.custom_text.strip(), "volume_number": number}}
    result = await generate(agents.OUTLINE_DIRECTION_ADOPT, context, payload)
    return {"volume_number": number, "direction": result.model_dump()}


@router.post("/projects/{project_id}/outline-plan/skeleton", summary="把选定方向拆成阶段骨架")
async def outline_plan_skeleton(project_id: int, payload: OutlinePlanRequest,
                                user: CurrentAccount, engine: Database):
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
    return {"volume_number": number, "skeleton": result.model_dump()}


@router.post("/projects/{project_id}/outline-plan/requirements",
             summary="按骨架列出本卷角色与势力需求")
async def outline_plan_requirements(project_id: int, payload: OutlinePlanRequest,
                                    user: CurrentAccount, engine: Database):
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
    return {"volume_number": number, "requirements": result.model_dump()}


@router.post("/projects/{project_id}/outline-plan/brief", summary="汇总并返回规划简报")
async def outline_plan_brief(project_id: int, payload: OutlinePlanRequest,
                             user: CurrentAccount, engine: Database):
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
    )
    return {"volume_number": number, "brief": brief, "plot_progression": brief_plot_progression(brief)}
