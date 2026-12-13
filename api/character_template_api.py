"""账号级角色模板库：由经典角色分析智能体生成人物构造，保存、共享、删除。"""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from agents import writing_agents as agents
from api.account_api import CurrentAccount
from api.database import Database
from api.novel_writing_api import generate
from api.writing_schemas import CharacterTemplateChatRequest, CharacterTemplateDraft, WritingInput
from db import character_templates as template_db


router = APIRouter(prefix="/character-templates", tags=["角色模板库"])


class CharacterTemplateAnalyzeRequest(WritingInput):
    character: str = Field(min_length=1, max_length=80)
    work: str = Field(default="", max_length=120)
    genre: str = Field(default="", max_length=40)


class CharacterTemplateSaveRequest(BaseModel):
    templates: list[CharacterTemplateDraft] = Field(min_length=1, max_length=20)


class CharacterTemplateShareRequest(BaseModel):
    shared: bool


@router.get("", summary="列出已收藏的角色模板")
async def list_character_templates(account: CurrentAccount, engine: Database,
                                   query: str = Query(default="", max_length=100),
                                   genre: str = Query(default="", max_length=40),
                                   limit: int = Query(default=100, ge=1, le=200)):
    items = await run_in_threadpool(template_db.list_templates, engine, account.id, query, limit, genre)
    return {"items": items}


@router.post("/analyze", summary="由角色分析智能体生成人物构造")
async def analyze_character_template(payload: CharacterTemplateAnalyzeRequest,
                                     account: CurrentAccount, engine: Database):
    context = {
        "character": payload.character.strip(),
        "work": payload.work.strip(),
        "genre": payload.genre.strip(),
    }
    artifact = await generate(agents.CHARACTER_TEMPLATE_ANALYST, context, payload)
    return {"character": payload.character.strip(),
            "templates": [item.model_dump() for item in artifact.templates]}


@router.post("/chat", summary="通过持续对话整理角色模板")
async def chat_character_template(payload: CharacterTemplateChatRequest,
                                  account: CurrentAccount, engine: Database):
    context = {
        "character": payload.character.strip(),
        "work": payload.work.strip(),
        "genre": payload.genre.strip(),
        "messages": [message.model_dump() for message in payload.messages],
        "template": payload.template.model_dump() if payload.template else None,
    }
    artifact = await generate(agents.CHARACTER_TEMPLATE_CHAT, context, payload)
    base = payload.template.model_dump() if payload.template else {}
    updated = artifact.template.model_dump() if artifact.template else {}
    # 模型偶尔只返回本轮改动/空 template；保留旧字段并合并非空值，避免右侧总结被清空。
    for key, value in updated.items():
        if value not in (None, "", [], {}):
            base[key] = value
    return {"reply": artifact.reply, "template": base or None}


@router.post("", summary="保存选中的角色模板")
async def save_character_templates(payload: CharacterTemplateSaveRequest,
                                   account: CurrentAccount, engine: Database):
    rows, created, updated = await run_in_threadpool(
        template_db.save_templates, engine, account.id,
        [item.model_dump() for item in payload.templates])
    summary = f"新增 {created} 个，更新 {updated} 个已有模板。"
    return {"items": rows, "created": created, "updated": updated, "summary": summary}


@router.put("/{template_id}", summary="更新已有角色模板")
async def update_character_template(template_id: int, payload: CharacterTemplateDraft,
                                    account: CurrentAccount, engine: Database):
    item = await run_in_threadpool(
        template_db.update_template, engine, account.id, template_id, payload.model_dump(mode="json"))
    if not item:
        raise HTTPException(404, "角色模板不存在或不属于当前账号")
    return {"item": item}


@router.patch("/{template_id}", summary="设置角色模板是否共享给全账号")
async def share_character_template(template_id: int, payload: CharacterTemplateShareRequest,
                                   account: CurrentAccount, engine: Database):
    item = await run_in_threadpool(
        template_db.set_template_shared, engine, account.id, template_id, payload.shared)
    if not item:
        raise HTTPException(404, "角色模板不存在或不属于当前账号")
    return {"item": item}


@router.delete("/{template_id}", status_code=204, summary="删除角色模板")
async def delete_character_template(template_id: int, account: CurrentAccount, engine: Database):
    removed = await run_in_threadpool(template_db.delete_template, engine, account.id, template_id)
    if not removed:
        raise HTTPException(404, "角色模板不存在")
    return None
