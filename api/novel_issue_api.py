"""Book-level consistency issue lifecycle APIs."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from api import generation_jobs
from api.account_api import CurrentAccount
from api.database import Database, transaction
from api.novel_consistency_api import book_consistency_state
from api.novel_schemas import RowId
from api.ownership import require_owned, require_resource
from db import consistency_issues as issue_db


router = APIRouter(prefix="/writing", tags=["一致性问题"])


class IssueStatusUpdate(BaseModel):
    status: Literal["open", "accepted", "fixing", "resolved", "waived", "stale"]
    reason: str = ""


@router.get("/projects/{project_id}/consistency/issues", summary="分页列出一致性问题生命周期")
async def list_consistency_issues(project_id: RowId, user: CurrentAccount, engine: Database,
                                  status: str | None = None, severity: str | None = None,
                                  category: str | None = None,
                                  limit: int = Query(default=100, ge=1, le=300),
                                  offset: int = Query(default=0, ge=0)):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    result = await run_in_threadpool(
        issue_db.list_issues, engine, project_id, status=status, severity=severity,
        category=category, limit=limit, offset=offset)
    # The persistent status is the author's decision; staleness is derived from
    # the current book baseline so an old issue does not look valid after edits.
    await generation_jobs.store.flush()
    book = await run_in_threadpool(book_consistency_state, engine, project_id)
    stale_ids = {int(row["chapter_id"]) for row in (book.get("coverage") or {}).get("chapters") or []
                 if row.get("state") != "current"}
    for item in result["items"]:
        stale = sorted(set(int(value) for value in item.get("evidence_chapter_ids") or []) & stale_ids)
        item["stale_chapter_ids"] = stale
        item["effective_status"] = "stale" if (stale and item["status"] in issue_db.BLOCKING_STATUSES) \
            else item["status"]
    result["book_available"] = bool(book.get("available"))
    result["stale_chapter_ids"] = sorted(stale_ids)
    return result

@router.post("/projects/{project_id}/consistency/issues/{issue_id}/status",
             summary="更新一致性问题状态（含作者豁免）")
def update_consistency_issue(project_id: RowId, issue_id: RowId, payload: IssueStatusUpdate,
                             user: CurrentAccount, engine: Database):
    with transaction(engine) as connection:
        require_owned(connection, "novel_project", project_id, user.id)
    if payload.status == "waived" and not payload.reason.strip():
        raise HTTPException(422, "豁免一致性问题必须填写原因")
    updated = issue_db.update_issue_status(
        engine, project_id, issue_id, payload.status, reason=payload.reason.strip(), account_id=user.id)
    if updated is None:
        raise HTTPException(404, "一致性问题不存在")
    return updated
