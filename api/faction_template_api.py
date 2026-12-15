"""账号级势力模板库：对话整理、保存、删除。"""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from agents import writing_agents as agents
from api.account_api import CurrentAccount
from api.database import Database
from api.novel_writing_api import generate
from api.template_links import remove_faction_links, sync_faction_links
from api.writing_schemas import FactionTemplateChatRequest, FactionTemplateDraft
from db import faction_templates as faction_db


router = APIRouter(prefix="/faction-templates", tags=["势力模板库"])


class FactionTemplateSaveRequest(BaseModel):
    templates: list[FactionTemplateDraft] = Field(min_length=1, max_length=4)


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
