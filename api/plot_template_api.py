"""账号级剧情模板库：模型分析作品剧情结构，保存后供大纲/章节参考。"""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from agents import writing_agents as agents
from api.account_api import CurrentAccount
from api.database import Database
from api.novel_writing_api import generate
from api.writing_schemas import PlotTemplateAnalyzeRequest, PlotTemplateDraft
from db import plot_templates as plot_db


router = APIRouter(prefix="/plot-templates", tags=["剧情模板库"])


class PlotTemplateSaveRequest(BaseModel):
    templates: list[PlotTemplateDraft] = Field(min_length=1, max_length=4)


@router.get("", summary="列出已保存的剧情模板")
async def list_plot_templates(account: CurrentAccount, engine: Database,
                              query: str = Query(default="", max_length=100),
                              limit: int = Query(default=100, ge=1, le=200)):
    items = await run_in_threadpool(plot_db.list_templates, engine, account.id, query, limit)
    return {"items": items}


@router.post("/analyze", summary="分析剧情结构并生成多节点模板")
async def analyze_plot_template(payload: PlotTemplateAnalyzeRequest,
                                account: CurrentAccount, engine: Database):
    context = {
        "novel": payload.novel.strip(),
        "plot_info": payload.plot_info.strip(),
        "genre": payload.genre.strip(),
    }
    artifact = await generate(agents.PLOT_TEMPLATE_ANALYST, context, payload)
    return {"novel": payload.novel.strip(),
            "templates": [item.model_dump() for item in artifact.templates]}


@router.post("", summary="保存剧情模板")
async def save_plot_templates(payload: PlotTemplateSaveRequest,
                              account: CurrentAccount, engine: Database):
    rows, created, updated = await run_in_threadpool(
        plot_db.save_templates, engine, account.id, [item.model_dump() for item in payload.templates])
    summary = f"新增 {created} 个，更新 {updated} 个已有模板。"
    return {"items": rows, "created": created, "updated": updated, "summary": summary}


@router.delete("/{template_id}", status_code=204, summary="删除剧情模板")
async def delete_plot_template(template_id: int, account: CurrentAccount, engine: Database):
    removed = await run_in_threadpool(plot_db.delete_template, engine, account.id, template_id)
    if not removed:
        raise HTTPException(404, "剧情模板不存在")
    return None
