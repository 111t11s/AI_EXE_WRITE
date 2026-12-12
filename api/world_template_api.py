"""账号级世界观模板库：对话整理与保存。"""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from agents import writing_agents as agents
from api.account_api import CurrentAccount
from api.database import Database
from api.novel_writing_api import generate
from api.writing_schemas import WorldTemplateChatRequest, WorldTemplateDraft
from db import world_templates as world_db


router = APIRouter(prefix="/world-templates", tags=["世界观模板库"])


class WorldTemplateSaveRequest(BaseModel):
    templates: list[WorldTemplateDraft] = Field(min_length=1, max_length=4)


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
