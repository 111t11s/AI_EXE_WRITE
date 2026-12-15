"""账号级势力模板库：对话整理、批量分析、保存、删除。"""

import asyncio
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from agents import writing_agents as agents
from agents.llm_streaming import emit_generation_event
from api import generation_jobs
from api.account_api import CurrentAccount
from api.batch_jobs import start_child
from api.database import Database
from api.novel_writing_api import generate
from api.template_links import create_faction_template, remove_faction_links, sync_faction_links
from api.writing_schemas import (FactionTemplateBatchAnalyzeRequest, FactionTemplateChatRequest,
                                 FactionTemplateDraft)
from db import faction_templates as faction_db


router = APIRouter(prefix="/faction-templates", tags=["势力模板库"])


class FactionTemplateSaveRequest(BaseModel):
    templates: list[FactionTemplateDraft] = Field(min_length=1, max_length=4)


async def _batch_analyze_factions(items, payload: FactionTemplateBatchAnalyzeRequest,
                                  account: CurrentAccount, engine: Database) -> dict:
    total = len(items)
    semaphore = asyncio.Semaphore(5)
    # 一次性把所有势力子任务发出去并行执行；同批最多同时执行 5 条。
    async def run_scheduled(item):
        async with semaphore:
            return await create_faction_template(
                engine, account.id, item.name.strip(), item.source.strip(), "", payload,
                item.cut_in_goal.strip() or "综合", item.faction_info.strip())

    scheduled = []
    for index, item in enumerate(items, 1):
        name = item.name.strip()
        source = item.source.strip()
        job = start_child(
            account_id=account.id, kind="faction_template",
            title=f"势力模板分析 · {name}",
            extra={"name": name, "source": source,
                   "cut_in_goal": item.cut_in_goal.strip() or "综合"},
            operation=lambda it=item: run_scheduled(it))
        scheduled.append((index, name, source, job))
    emit_generation_event("status", message=f"已并行发起 {total} 个势力模板分析子任务，等待完成…")
    finished = 0

    async def collect(index, name, source, job):
        nonlocal finished
        try:
            result = await generation_jobs.store.wait(job)
            template = result.get("template") or {}
            entry = {
                "index": index, "name": name, "source": template.get("source") or source,
                "status": "completed", "created": result.get("created", 0),
                "updated": result.get("updated", 0), "summary": template.get("summary", ""),
                "members": template.get("members") or [],
            }
            warning = None
        except HTTPException as exc:
            entry = {"index": index, "name": name, "source": source, "status": "failed",
                     "message": str(exc.detail)}
            warning = f"第 {index} 条（{name}）：{exc.detail}"
        except Exception:
            entry = {"index": index, "name": name, "source": source, "status": "failed",
                     "message": "分析过程异常"}
            warning = f"第 {index} 条（{name}）：分析过程异常"
        finished += 1
        emit_generation_event("status", message=f"并行分析：已完成 {finished}/{total} 条…")
        return entry, warning

    outcomes = await asyncio.gather(*(collect(*row) for row in scheduled))
    entries = [entry for entry, _ in outcomes]
    warnings = [warning for _, warning in outcomes if warning]
    completed = sum(1 for entry in entries if entry["status"] == "completed")
    return {"total": total, "completed_count": completed, "failed_count": total - completed,
            "items": entries, "warnings": warnings[:20]}


@router.get("", summary="列出已保存的势力模板")
async def list_faction_templates(account: CurrentAccount, engine: Database,
                                 query: str = Query(default="", max_length=100),
                                 limit: int = Query(default=100, ge=1, le=200)):
    items = await run_in_threadpool(faction_db.list_templates, engine, account.id, query, limit)
    return {"items": items}


@router.post("/chat", summary="通过持续对话整理势力模板")
async def chat_faction_template(payload: FactionTemplateChatRequest,
                                account: CurrentAccount, engine: Database):
    context = {
        "name": payload.name.strip(),
        "source": payload.source.strip(),
        "faction_info": payload.faction_info.strip(),
        "cut_in_goal": payload.cut_in_goal.strip(),
        "messages": [message.model_dump() for message in payload.messages],
        "template": payload.template.model_dump() if payload.template else None,
    }
    artifact = await generate(agents.FACTION_TEMPLATE_CHAT, context, payload)
    base = payload.template.model_dump() if payload.template else {}
    updated = artifact.template.model_dump() if artifact.template else {}
    provided = set(artifact.template.model_fields_set) if artifact.template else set()
    for key, value in updated.items():
        if key == "members":
            if key in provided:
                base[key] = value
        elif value not in (None, "", [], {}):
            base[key] = value
    return {"reply": artifact.reply, "template": base or None}


@router.post("/analyze/batch/tasks", status_code=202, summary="批量后台分析势力模板")
async def start_faction_template_batch(payload: FactionTemplateBatchAnalyzeRequest,
                                       account: CurrentAccount, engine: Database):
    return generation_jobs.store.start(
        account_id=account.id, key=f"faction-template-batch:{uuid4().hex}",
        kind="faction_template_batch", title=f"势力模板批量分析 · {len(payload.items)} 条",
        request=payload.model_dump(mode="json"),
        operation=lambda: _batch_analyze_factions(payload.items, payload, account, engine),
    ).summary()


@router.post("", summary="保存势力模板")
async def save_faction_templates(payload: FactionTemplateSaveRequest,
                                 account: CurrentAccount, engine: Database):
    rows, created, updated = await run_in_threadpool(
        faction_db.save_templates, engine, account.id, [item.model_dump() for item in payload.templates])
    await run_in_threadpool(
        sync_faction_links, engine, account.id, [(item.name, item.source) for item in payload.templates])
    rows = await run_in_threadpool(faction_db.list_templates, engine, account.id, "", 200)
    return {"items": rows, "created": created, "updated": updated,
            "summary": f"新增 {created} 个，更新 {updated} 个已有势力模板。"}


@router.delete("/{template_id}", status_code=204, summary="删除势力模板")
async def delete_faction_template(template_id: int, account: CurrentAccount, engine: Database):
    existing = await run_in_threadpool(faction_db.get_template, engine, account.id, template_id)
    removed = await run_in_threadpool(faction_db.delete_template, engine, account.id, template_id)
    if not removed:
        raise HTTPException(404, "势力模板不存在")
    if existing:
        await run_in_threadpool(remove_faction_links, engine, account.id,
                                existing["name"], existing["source"])
    return None
