"""Canon ledger APIs: candidates, manual assertions, deterministic checks and backfill tasks."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from api import canon_ledger, generation_jobs
from api.account_api import CurrentAccount
from api.database import Database, transaction
from api.novel_schemas import RowId
from api.ownership import require_owned, require_readable, require_resource


router = APIRouter(prefix="/writing", tags=["正典账本"])


class CanonAssertionCreate(BaseModel):
    entity_type: str = Field(min_length=1, max_length=32)
    entity_key: str = Field(min_length=1, max_length=200)
    entity_name: str = Field(default="", max_length=200)
    attribute: str = Field(min_length=1, max_length=64)
    value: str = ""
    valid_from_chapter: int | None = Field(default=None, ge=1)
    valid_to_chapter: int | None = Field(default=None, ge=1)
    source_chapter_id: int | None = None
    source_quote: str = ""
    origin: Literal["blueprint", "outline", "summary", "progress", "fact", "chapter", "manual"] = "manual"
    validity_kind: Literal["fact", "belief", "rumor", "plan"] = "fact"
    status: Literal["candidate", "established"] = "established"
    confidence: float = Field(default=1.0, ge=0, le=1)
    supersedes_id: int | None = None


class CanonStatusUpdate(BaseModel):
    status: Literal["candidate", "established", "superseded", "rejected"]


@router.get("/projects/{project_id}/canon/assertions", summary="列出正典断言")
def list_canon_assertions(project_id: RowId, user: CurrentAccount, engine: Database,
                          status: str | None = None, validity_kind: str | None = None,
                          entity_type: str | None = None, entity_key: str | None = None,
                          limit: int = Query(default=100, ge=1, le=500),
                          offset: int = Query(default=0, ge=0)):
    with transaction(engine) as connection:
        require_readable(connection, "novel_project", project_id, user)
        return canon_ledger.list_assertions(
            connection, project_id, status=status, validity_kind=validity_kind,
            entity_type=entity_type, entity_key=entity_key, limit=limit, offset=offset)


@router.post("/projects/{project_id}/canon/assertions", status_code=201, summary="新增一条手工正典断言")
def create_canon_assertion(project_id: RowId, payload: CanonAssertionCreate, user: CurrentAccount,
                           engine: Database):
    with transaction(engine) as connection:
        require_owned(connection, "novel_project", project_id, user.id)
        return canon_ledger.create_assertion(connection, project_id, payload.model_dump())


@router.post("/canon/assertions/{assertion_id}/status", summary="确认/废弃/拒绝正典断言")
def set_canon_status(assertion_id: RowId, payload: CanonStatusUpdate, user: CurrentAccount,
                     engine: Database):
    with transaction(engine) as connection:
        assertion = canon_ledger.get_assertion(connection, assertion_id)
        if assertion is None:
            raise HTTPException(404, "正典断言不存在")
        require_owned(connection, "novel_project", assertion["project_id"], user.id)
        return canon_ledger.set_status(connection, assertion, payload.status)


@router.get("/projects/{project_id}/canon/check", summary="运行正典 L0 确定性检查")
async def check_canon(project_id: RowId, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    return await run_in_threadpool(canon_ledger.canon_health, engine, project_id)


@router.get("/chapters/{chapter_id}/plan/precheck", summary="章前正典预检")
async def precheck_chapter_plan(chapter_id: RowId, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_chapter", chapter_id, user.id)
    return await run_in_threadpool(canon_ledger.chapter_plan_precheck, engine, chapter_id)


@router.post("/projects/{project_id}/canon/extract/tasks", status_code=202, summary="从人物进展与事实词典回填正典候选")
async def start_canon_extraction(project_id: RowId, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)

    async def operation():
        return await run_in_threadpool(canon_ledger.extract_candidates, engine, project_id)

    job = generation_jobs.store.start(
        account_id=user.id, key=f"canon-extract:{project_id}", kind="canon_extract",
        title="初始化正典账本", project_id=project_id, resource_id=project_id,
        request={}, operation=operation)
    return job.summary()
