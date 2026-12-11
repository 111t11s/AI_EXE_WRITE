"""账号级角色模板库：联网检索、保存、删除，供角色生成参考。"""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from agents import writing_agents as agents
from agents.web_search import WebSearchError, search_web
from api.account_api import CurrentAccount
from api.database import Database
from api.novel_writing_api import generate
from api.writing_schemas import CharacterTemplateDraft, WritingInput
from db import character_templates as template_db


router = APIRouter(prefix="/character-templates", tags=["角色模板库"])


class CharacterTemplateSearchRequest(WritingInput):
    query: str = Field(min_length=1, max_length=80)
    work: str = Field(default="", max_length=120)
    genre: str = Field(default="", max_length=40)


class CharacterTemplateSaveRequest(BaseModel):
    templates: list[CharacterTemplateDraft] = Field(min_length=1, max_length=20)


class CharacterTemplateShareRequest(BaseModel):
    shared: bool


@router.get("", summary="列出已收藏的角色模板")
async def list_character_templates(account: CurrentAccount, engine: Database,
                                   query: str = Query(default="", max_length=100),
                                   limit: int = Query(default=100, ge=1, le=200)):
    items = await run_in_threadpool(template_db.list_templates, engine, account.id, query, limit)
    return {"items": items}


@router.post("/search", summary="联网检索并整理经典角色模板")
async def search_character_templates(payload: CharacterTemplateSearchRequest,
                                     account: CurrentAccount, engine: Database):
    query = " ".join(part for part in (payload.query.strip(), payload.work.strip(),
                                       "人物 性格 经历 成长 分析 小说") if part)
    try:
        results = await run_in_threadpool(search_web, query, 8)
    except WebSearchError as exc:
        raise HTTPException(502, str(exc)) from None
    context = {
        "query": payload.query.strip(),
        "work": payload.work.strip(),
        "genre": payload.genre.strip(),
        "search_results": results,
    }
    artifact = await generate(agents.CHARACTER_TEMPLATE_CURATOR, context, payload)
    return {"query": payload.query.strip(), "templates": [item.model_dump() for item in artifact.templates]}


@router.post("", summary="保存选中的角色模板")
async def save_character_templates(payload: CharacterTemplateSaveRequest,
                                   account: CurrentAccount, engine: Database):
    rows = await run_in_threadpool(
        template_db.save_templates, engine, account.id,
        [item.model_dump() for item in payload.templates])
    return {"items": rows}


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
