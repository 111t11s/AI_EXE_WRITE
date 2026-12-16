"""账号级世界观模板库：对话整理、批量分析与保存。"""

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
from api.writing_schemas import (WorldTemplateBatchAnalyzeRequest, WorldTemplateChatRequest,
                                 WorldTemplateDraft)
from db import world_templates as world_db


router = APIRouter(prefix="/world-templates", tags=["世界观模板库"])


class WorldTemplateSaveRequest(BaseModel):
    templates: list[WorldTemplateDraft] = Field(min_length=1, max_length=4)


async def _analyze_and_save_world(engine, account_id: int, name: str, source: str,
                                  analysis_mode: str, world_info: str, payload) -> dict:
    mode = str(analysis_mode or "").strip() or "综合"
    messages = [{"role": "user", "content": f"请按「{mode}」对《{name}》做一轮通用世界观构造分析。"}]
    if str(world_info or "").strip():
        messages.append({"role": "user", "content": f"补充信息：{str(world_info).strip()}"})
    context = {
        "name": name,
        "source": source,
        "analysis_mode": mode,
        "messages": messages,
        "template": None,
    }
    emit_generation_event("status", message=f"正在整理世界观模板「{name}」…")
    artifact = await generate(agents.WORLD_TEMPLATE_CHAT, context, payload)
    template = artifact.template.model_dump(mode="json") if artifact.template else None
    if not template:
        raise HTTPException(502, "模型没有返回世界观模板，未保存")
    template["name"] = name
    template["source"] = source
    emit_generation_event("status", message=f"正在保存世界观模板「{name}」…")
    rows, created, updated = await run_in_threadpool(
        world_db.save_templates, engine, account_id, [template])
    saved = next((row for row in rows if row["name"] == name and row["source"] == source), None)
    return {"template": saved or template, "created": created, "updated": updated,
            "reply": artifact.reply}


async def _batch_analyze_worlds(items, payload: WorldTemplateBatchAnalyzeRequest,
                                account: CurrentAccount, engine: Database) -> dict:
    total = len(items)
    semaphore = asyncio.Semaphore(5)

    async def run_scheduled(item):
        async with semaphore:
            return await _analyze_and_save_world(
                engine, account.id, item.name.strip(), item.source.strip(),
                item.analysis_mode.strip() or "综合", item.world_info.strip(), payload)

    scheduled = []
    for index, item in enumerate(items, 1):
        name = item.name.strip()
        source = item.source.strip()
        job = start_child(
            account_id=account.id, kind="world_template_analyze",
            title=f"世界观模板分析 · {name}",
            extra={"name": name, "source": source,
                   "analysis_mode": item.analysis_mode.strip() or "综合"},
            operation=lambda it=item: run_scheduled(it))
        scheduled.append((index, name, source, job))
    emit_generation_event("status", message=f"已并行发起 {total} 个世界观模板分析子任务，等待完成…")
    finished = 0

    async def collect(index, name, source, job):
        nonlocal finished
        try:
            result = await generation_jobs.store.wait(job)
            template = result.get("template") or {}
            entry = {
                "index": index, "name": name, "source": source, "status": "completed",
                "created": result.get("created", 0), "updated": result.get("updated", 0),
                "genre": template.get("genre", ""), "summary": template.get("summary", ""),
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


@router.post("/analyze/batch/tasks", status_code=202, summary="批量后台分析世界观模板")
async def start_world_template_batch(payload: WorldTemplateBatchAnalyzeRequest,
                                     account: CurrentAccount, engine: Database):
    return generation_jobs.store.start(
        account_id=account.id, key=f"world-template-batch:{uuid4().hex}",
        kind="world_template_batch", title=f"世界观模板批量分析 · {len(payload.items)} 条",
        request=payload.model_dump(mode="json"),
        operation=lambda: _batch_analyze_worlds(payload.items, payload, account, engine),
    ).summary()


@router.get("", summary="列出已保存的世界观模板")
async def list_world_templates(account: CurrentAccount, engine: Database,
                               query: str = Query(default="", max_length=100),
                               limit: int = Query(default=100, ge=1, le=200)):
    items = await run_in_threadpool(world_db.list_templates, engine, account.id, query, limit)
    return {"items": items}


@router.post("/chat", summary="通过持续对话整理世界观模板")
async def chat_world_template(payload: WorldTemplateChatRequest,
                              account: CurrentAccount, engine: Database):
    context = {
        "name": payload.name.strip(),
        "source": payload.source.strip(),
        "analysis_mode": payload.analysis_mode.strip(),
        "messages": [message.model_dump() for message in payload.messages],
        "template": payload.template.model_dump() if payload.template else None,
    }
    artifact = await generate(agents.WORLD_TEMPLATE_CHAT, context, payload)
    base = payload.template.model_dump() if payload.template else {}
    updated = artifact.template.model_dump() if artifact.template else {}
    for key, value in updated.items():
        if value not in (None, "", [], {}):
            base[key] = value
    return {"reply": artifact.reply, "template": base or None}


@router.post("", summary="保存世界观模板")
async def save_world_templates(payload: WorldTemplateSaveRequest,
                               account: CurrentAccount, engine: Database):
    rows, created, updated = await run_in_threadpool(
        world_db.save_templates, engine, account.id, [item.model_dump() for item in payload.templates])
    return {"items": rows, "created": created, "updated": updated,
            "summary": f"新增 {created} 个，更新 {updated} 个已有世界观模板。"}


@router.delete("/{template_id}", status_code=204, summary="删除世界观模板")
async def delete_world_template(template_id: int, account: CurrentAccount, engine: Database):
    removed = await run_in_threadpool(world_db.delete_template, engine, account.id, template_id)
    if not removed:
        raise HTTPException(404, "世界观模板不存在")
    return None
