"""统一审批中心：聚合待审核的新角色/势力与技法维度。"""

import json
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from api.account_api import CurrentAccount
from api.database import Database, transaction
from api.novel_tables import tables
from db import novel_analysis as analysis_db
from db import consistency_approvals as consistency_db
from db.entity_reviews import entity_review


router = APIRouter(prefix="/approvals", tags=["审批中心"])


def _load(value):
    try:
        return json.loads(value) if value else []
    except (TypeError, ValueError):
        return []


def _entity_reviews(engine, account_id: int) -> list[dict]:
    project, chapter = tables["novel_project"], tables["novel_chapter"]
    with transaction(engine) as connection:
        rows = connection.execute(
            select(entity_review, project.c.title.label("project_title"),
                   chapter.c.chapter_number).join(
                project, project.c.id == entity_review.c.project_id).join(
                chapter, chapter.c.id == entity_review.c.chapter_id).where(
                entity_review.c.account_id == account_id,
                entity_review.c.status == "pending").order_by(
                entity_review.c.created_at.desc(), entity_review.c.id.desc())).mappings().all()
    return [{
        "id": row["id"], "project_id": row["project_id"], "project_title": row["project_title"],
        "chapter_id": row["chapter_id"], "chapter_number": row["chapter_number"],
        "entity_type": row["entity_type"], "name": row["name"],
        "details": _load(row["details"]) or {}, "evidence": _load(row["evidence"]) or [],
        "created_at": str(row["created_at"]),
    } for row in rows]


def _technique_candidates(engine, account_id: int) -> list[dict]:
    return analysis_db.list_candidates(engine, account_id, "pending")


def _consistency_issues(engine, account_id: int) -> list[dict]:
    items = consistency_db.list_pending(engine, account_id)
    project, chapter = tables["novel_project"], tables["novel_chapter"]
    project_ids = {row["project_id"] for row in items}
    evidence_chapter_ids = {
        evidence.get("chapter_id") for row in items
        for evidence in (row.get("issue") or {}).get("evidence") or []
        if isinstance(evidence, dict) and evidence.get("chapter_id")
    }
    with transaction(engine) as connection:
        projects = {row["id"]: row["title"] for row in connection.execute(
            select(project.c.id, project.c.title).where(project.c.id.in_(project_ids))).mappings()} if project_ids else {}
        chapters = {row["id"]: row["chapter_number"] for row in connection.execute(
            select(chapter.c.id, chapter.c.chapter_number).where(
                chapter.c.id.in_(evidence_chapter_ids))).mappings()} if evidence_chapter_ids else {}
    for item in items:
        issue = item.get("issue") or {}
        item["project_title"] = projects.get(item["project_id"], "未命名小说")
        item["chapter_numbers"] = sorted({
            chapters[evidence["chapter_id"]] for evidence in issue.get("evidence") or []
            if isinstance(evidence, dict) and evidence.get("chapter_id") in chapters})
    return items


class ConsistencyApprovalStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["approved", "rejected"]


@router.get("", summary="查询当前账号所有待审批任务")
async def list_approvals(user: CurrentAccount, engine: Database) -> dict:
    entities = await run_in_threadpool(_entity_reviews, engine, user.id)
    techniques = await run_in_threadpool(_technique_candidates, engine, user.id)
    consistency = await run_in_threadpool(_consistency_issues, engine, user.id)
    return {
        "entity_reviews": entities,
        "technique_candidates": techniques,
        "consistency_issues": consistency,
        "counts": {"entity_reviews": len(entities), "technique_candidates": len(techniques),
                   "consistency_issues": len(consistency),
                   "total": len(entities) + len(techniques) + len(consistency)},
    }


@router.post("/consistency/{approval_id}/status", summary="标记一致性修复意见的处理状态")
async def mark_consistency_approval(approval_id: int, payload: ConsistencyApprovalStatus,
                                    user: CurrentAccount, engine: Database) -> dict:
    items = await run_in_threadpool(consistency_db.list_pending, engine, user.id)
    item = next((row for row in items if row["id"] == approval_id), None)
    if item is None:
        raise HTTPException(404, "待审批修复意见不存在或已处理")
    ok = await run_in_threadpool(
        consistency_db.mark, engine, user.id, item["project_id"], approval_id, payload.status)
    if not ok:
        raise HTTPException(404, "待审批修复意见不存在或已处理")
    return {"id": approval_id, "status": payload.status}
