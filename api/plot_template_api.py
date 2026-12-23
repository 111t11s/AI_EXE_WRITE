"""账号级剧情模板库：分析作品剧情结构，保存后供大纲/章节参考；分析提交到任务中心。"""

import asyncio
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from agents import writing_agents as agents
from agents.llm_streaming import emit_generation_event
from api import generation_jobs
from api.account_api import CurrentAccount
from api.batch_jobs import retry_operation, start_child
from api.database import Database
from api.novel_writing_api import generate
from api.writing_schemas import PlotTemplateAnalyzeRequest, PlotTemplateDraft, WritingInput
from db import plot_templates as plot_db


router = APIRouter(prefix="/plot-templates", tags=["剧情模板库"])


class PlotTemplateSaveRequest(BaseModel):
    templates: list[PlotTemplateDraft] = Field(min_length=1, max_length=4)


class PlotTemplateBatchItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    novel: str = Field(min_length=1, max_length=160)
    plot_info: str = Field(default="", max_length=6000)
    genre: str = Field(default="", max_length=40)
    source: str = Field(default="", max_length=200)
    template_type: Literal["完整剧情", "开头模板", "过渡模板", "副本探索模板"] = "完整剧情"


class PlotTemplateBatchAnalyzeRequest(WritingInput):
    items: list[PlotTemplateBatchItem] = Field(min_length=1, max_length=30)


def _plot_info(novel: str, plot_info: str) -> str:
    return plot_info.strip() or f"请按公开设定分析《{novel}》的通用剧情结构。"


async def _analyze_and_save_plot(engine, account_id: int, novel: str, plot_info: str,
                                 genre: str, source: str, payload: WritingInput,
                                 template_type: str = "完整剧情") -> dict:
    context = {"novel": novel, "plot_info": _plot_info(novel, plot_info),
               "genre": genre, "template_type": template_type}
    emit_generation_event("status", message=f"正在分析《{novel}》的剧情结构…")
    artifact = await generate(agents.PLOT_TEMPLATE_ANALYST, context, payload)
    templates = [item.model_dump(mode="json") for item in artifact.templates
                 if (item.template_type or "完整剧情") == template_type]
    if not templates:
        raise HTTPException(502, f"没有生成「{template_type}」剧情模板，未保存任何模板")
    if source:
        for item in templates:
            item["source"] = source
    emit_generation_event("status", message=f"正在保存 {len(templates)} 个剧情模板到模板库…")
    _, created, updated = await run_in_threadpool(
        plot_db.save_templates, engine, account_id, templates)
    return {
        "novel": novel,
        "templates": templates,
        "created": created,
        "updated": updated,
        "summary": f"剧情模板已保存：新增 {created} 个，更新 {updated} 个。",
    }


async def _batch_analyze_plots(items, payload: PlotTemplateBatchAnalyzeRequest,
                               account: CurrentAccount, engine: Database) -> dict:
    total = len(items)
    child_payload = WritingInput(model=payload.model, thinking=payload.thinking)
    semaphore = asyncio.Semaphore(5)
    # 一次性把所有子任务都发出去并行执行；子任务不占账号 3 个并发名额。
    # 同一批最多同时执行 5 条，更多条目排队等待，避免一次性打爆模型网关。
    async def run_scheduled(novel, plot_info, genre, source, template_type):
        async with semaphore:
            return await _analyze_and_save_plot(
                engine, account.id, novel, plot_info, genre, source, child_payload, template_type)

    scheduled = []
    for index, item in enumerate(items, 1):
        novel = item.novel.strip()
        plot_info = item.plot_info.strip()
        genre = item.genre.strip()
        source = item.source.strip()
        template_type = (item.template_type or "完整剧情").strip() or "完整剧情"
        job = start_child(
            account_id=account.id, kind="plot_template",
            title=f"剧情模板分析 · {novel}",
            extra={"novel": novel, "genre": genre, "source": source, "template_type": template_type},
            operation=lambda n=novel, i=plot_info, g=genre, s=source, t=template_type:
                run_scheduled(n, i, g, s, t))
        scheduled.append((index, novel, job))
    emit_generation_event("status", message=f"已并行发起 {total} 个子任务，等待分析完成…")
    finished = 0

    async def collect(index, novel, job):
        nonlocal finished
        try:
            result = await generation_jobs.store.wait(job)
            entry = {
                "index": index, "novel": novel, "status": "completed",
                "created": result["created"], "updated": result["updated"],
                "summary": result["summary"],
                "templates": [{"name": row.get("name"), "template_type": row.get("template_type"),
                               "source": row.get("source")} for row in result["templates"]],
            }
            warning = None
        except HTTPException as exc:
            entry = {"index": index, "novel": novel, "status": "failed",
                     "message": str(exc.detail)}
            warning = f"第 {index} 条（{novel}）：{exc.detail}"
        except Exception:
            entry = {"index": index, "novel": novel, "status": "failed",
                     "message": "分析过程异常"}
            warning = f"第 {index} 条（{novel}）：分析过程异常"
        finished += 1
        emit_generation_event("status", message=f"并行分析：已完成 {finished}/{total} 条…")
        return entry, warning

    outcomes = await asyncio.gather(*(collect(*row) for row in scheduled))
    entries = [entry for entry, _ in outcomes]
    warnings = [warning for _, warning in outcomes if warning]
    completed = sum(1 for entry in entries if entry["status"] == "completed")
    return {"total": total, "completed_count": completed, "failed_count": total - completed,
            "items": entries, "warnings": warnings[:20]}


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
        "template_type": payload.template_type,
    }
    artifact = await generate(agents.PLOT_TEMPLATE_ANALYST, context, payload)
    templates = [item.model_dump() for item in artifact.templates
                 if (item.template_type or "完整剧情") == payload.template_type]
    source = payload.source.strip()
    if source:
        for item in templates:
            item["source"] = source
    return {"novel": payload.novel.strip(), "templates": templates}


@router.post("/analyze/tasks", status_code=202, summary="后台分析剧情模板并自动保存")
async def start_plot_template_analysis(payload: PlotTemplateAnalyzeRequest,
                                       account: CurrentAccount, engine: Database):
    novel = payload.novel.strip()
    plot_info = payload.plot_info.strip()
    genre = payload.genre.strip()
    source = payload.source.strip()
    return generation_jobs.store.start(
        account_id=account.id, key=f"plot-template:{uuid4().hex}",
        kind="plot_template", title=f"剧情模板分析 · {novel}",
        request=payload.model_dump(mode="json"),
        operation=retry_operation(lambda: _analyze_and_save_plot(
            engine, account.id, novel, plot_info, genre, source, payload, payload.template_type)),
    ).summary()


@router.post("/analyze/batch/tasks", status_code=202, summary="批量后台分析剧情模板")
async def start_plot_template_batch(payload: PlotTemplateBatchAnalyzeRequest,
                                    account: CurrentAccount, engine: Database):
    return generation_jobs.store.start(
        account_id=account.id, key=f"plot-template-batch:{uuid4().hex}",
        kind="plot_template_batch", title=f"剧情模板批量分析 · {len(payload.items)} 条",
        request=payload.model_dump(mode="json"),
        operation=lambda: _batch_analyze_plots(payload.items, payload, account, engine),
    ).summary()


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
