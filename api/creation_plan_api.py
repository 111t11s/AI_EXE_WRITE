"""创作工作台：世界观种子与后续势力/角色草稿的入口。"""

from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from agents import writing_agents as agents
from agents.llm_streaming import THINKING_MODE, emit_generation_event
from api import generation_jobs
from api.account_api import CurrentAccount
from api.database import Database, transaction
from api.novel_tables import tables
from api.ownership import require_resource
from api.writing_schemas import CreationPlanReceipt, CreationWorldSeed, WritingInput
from core.models import ModelProfileError, resolve_profile
from db import creation_plans as creation_db


router = APIRouter(prefix="/creation-plans", tags=["创作工作台"])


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


@router.put("/{plan_id}/world-seed", response_model=CreationPlanReceipt, summary="保存世界观种子")
async def save_world_seed(plan_id: int, payload: CreationWorldSeed, user: CurrentAccount,
                          engine: Database):
    await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    plan = await run_in_threadpool(
        creation_db.save_world_seed, engine, user.id, plan_id, payload.model_dump(mode="json"))
    if not plan:
        raise HTTPException(404, "创作计划不存在")
    return CreationPlanReceipt(**plan)


@router.post("/{plan_id}/world-seed/tasks", status_code=202, summary="生成世界观种子")
async def start_world_seed(plan_id: int, payload: WritingInput, user: CurrentAccount,
                           engine: Database):
    plan = await run_in_threadpool(_plan_or_404, engine, user.id, plan_id)
    project = await run_in_threadpool(_project, engine, plan["project_id"], user.id)

    async def operation():
        context = {"project": project, "creation_plan": plan}
        emit_generation_event("status", message="正在根据题材与写作要求建立世界观种子…")
        artifact = await _generate(agents.CREATION_WORLD_SEED, context, payload)
        saved = await run_in_threadpool(
            creation_db.save_world_seed, engine, user.id, plan_id, artifact.model_dump(mode="json"))
        if not saved:
            raise HTTPException(404, "创作计划不存在")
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
