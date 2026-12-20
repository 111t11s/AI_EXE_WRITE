"""账号级角色模板库：分析角色、保存、共享与删除；分析/扩展提交到任务中心。"""

import asyncio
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
from api.template_links import (remove_character_links, start_missing_faction_tasks,
                                sync_character_links)
from api.writing_schemas import (CharacterTemplateChatMessage, CharacterTemplateChatRequest,
                                 CharacterTemplateDraft, WritingInput)
from core.template_rules import ROLE_FUNCTIONS, ROLE_POSITIONS
from db import character_templates as template_db


router = APIRouter(prefix="/character-templates", tags=["角色模板库"])

DRAFT_FIELDS = ("name", "source", "genre", "category", "role_position", "role_functions",
                "lead_candidate", "archetype", "summary", "traits", "motivation", "conflict",
                "arc", "appeal", "charm", "skills", "factions", "tags", "source_url", "analysis")


class CharacterTemplateAnalyzeRequest(WritingInput):
    character: str = Field(min_length=1, max_length=80)
    work: str = Field(default="", max_length=120)
    genre: str = Field(default="", max_length=40)


class CharacterTemplateAnalyzeItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    character: str = Field(min_length=1, max_length=80)
    work: str = Field(default="", max_length=120)
    genre: str = Field(default="", max_length=40)


class CharacterTemplateBatchAnalyzeRequest(WritingInput):
    items: list[CharacterTemplateAnalyzeItem] = Field(min_length=1, max_length=30)


class CharacterTemplateExtendRequest(WritingInput):
    messages: list[CharacterTemplateChatMessage] = Field(min_length=1, max_length=24)


class CharacterTemplateSaveRequest(BaseModel):
    templates: list[CharacterTemplateDraft] = Field(min_length=1, max_length=20)


class CharacterTemplatePatchRequest(BaseModel):
    shared: bool | None = None
    role_position: str | None = None
    role_functions: list[str] | None = None
    lead_candidate: bool | None = None


# 旧名字保留给已有导入/调用方。
CharacterTemplateShareRequest = CharacterTemplatePatchRequest


def _draft_fields(row: dict) -> dict:
    """从已保存模板中取出可编辑字段（去掉 id/账号/时间等元数据）。"""
    return {key: row[key] for key in DRAFT_FIELDS if row.get(key) is not None}


async def _sync_after_character_save(engine, account_id: int, character_keys: list[tuple[str, str]],
                                     payload: WritingInput | None = None) -> None:
    """角色模板落库后同步势力成员；遇到势力模板库没有的势力自动发起创建任务。"""
    missing = await run_in_threadpool(sync_character_links, engine, account_id, character_keys)
    if not missing:
        return
    started = start_missing_faction_tasks(engine, account_id, missing, payload)
    if started:
        emit_generation_event(
            "status", message=f"已自动发起 {len(started)} 个势力模板创建任务，可在任务中心查看。")


async def _analyze_and_save_character(engine, account_id: int, character: str, work: str,
                                      genre: str, payload: WritingInput) -> dict:
    context = {"character": character, "work": work, "genre": genre}
    emit_generation_event("status", message=f"正在分析角色「{character}」…")
    artifact = await generate(agents.CHARACTER_TEMPLATE_ANALYST, context, payload)
    templates = [item.model_dump(mode="json") for item in artifact.templates]
    if not templates:
        raise HTTPException(502, "没有识别到该角色，未保存任何模板")
    emit_generation_event("status", message=f"正在保存 {len(templates)} 个角色模板到模板库…")
    _, created, updated = await run_in_threadpool(
        template_db.save_templates, engine, account_id, templates)
    await _sync_after_character_save(
        engine, account_id, [(item.get("name", ""), item.get("source", "")) for item in templates],
        payload)
    return {
        "character": character,
        "templates": templates,
        "created": created,
        "updated": updated,
        "summary": f"角色模板已保存：新增 {created} 个，更新 {updated} 个。",
    }


async def _batch_analyze_characters(items, payload: CharacterTemplateBatchAnalyzeRequest,
                                    account: CurrentAccount, engine: Database) -> dict:
    total = len(items)
    child_payload = WritingInput(model=payload.model, thinking=payload.thinking)
    semaphore = asyncio.Semaphore(5)
    # 一次性把所有子任务都发出去并行执行；子任务不占账号 3 个并发名额。
    # 同一批最多同时执行 5 条，更多条目排队等待，避免一次性打爆模型网关。
    async def run_scheduled(character, work, genre):
        async with semaphore:
            return await _analyze_and_save_character(
                engine, account.id, character, work, genre, child_payload)

    scheduled = []
    for index, item in enumerate(items, 1):
        character, work, genre = item.character.strip(), item.work.strip(), item.genre.strip()
        job = start_child(
            account_id=account.id, kind="character_template",
            title=f"角色模板分析 · {character}",
            extra={"character": character, "work": work, "genre": genre},
            operation=lambda c=character, w=work, g=genre: run_scheduled(c, w, g))
        scheduled.append((index, character, job))
    emit_generation_event("status", message=f"已并行发起 {total} 个子任务，等待分析完成…")
    finished = 0

    async def collect(index, character, job):
        nonlocal finished
        try:
            result = await generation_jobs.store.wait(job)
            entry = {
                "index": index, "character": character, "status": "completed",
                "created": result["created"], "updated": result["updated"],
                "summary": result["summary"],
                "templates": [{"name": row.get("name"), "category": row.get("category"),
                               "role_position": row.get("role_position"),
                               "role_functions": row.get("role_functions"),
                               "lead_candidate": row.get("lead_candidate"),
                               "source": row.get("source")} for row in result["templates"]],
            }
            warning = None
        except HTTPException as exc:
            entry = {"index": index, "character": character, "status": "failed",
                     "message": str(exc.detail)}
            warning = f"第 {index} 条（{character}）：{exc.detail}"
        except Exception:
            entry = {"index": index, "character": character, "status": "failed",
                     "message": "分析过程异常"}
            warning = f"第 {index} 条（{character}）：分析过程异常"
        finished += 1
        emit_generation_event("status", message=f"并行分析：已完成 {finished}/{total} 条…")
        return entry, warning

    outcomes = await asyncio.gather(*(collect(*row) for row in scheduled))
    entries = [entry for entry, _ in outcomes]
    warnings = [warning for _, warning in outcomes if warning]
    completed = sum(1 for entry in entries if entry["status"] == "completed")
    return {"total": total, "completed_count": completed, "failed_count": total - completed,
            "items": entries, "warnings": warnings[:20]}


async def _extend_character(engine, account_id: int, template_id: int,
                            payload: CharacterTemplateExtendRequest) -> dict:
    existing = await run_in_threadpool(template_db.get_template, engine, account_id, template_id)
    if not existing:
        raise HTTPException(404, "角色模板不存在或不属于当前账号")
    context = {
        "character": existing["name"],
        "work": existing["source"],
        "genre": existing["genre"],
        "messages": [message.model_dump() for message in payload.messages],
        "template": _draft_fields(existing),
    }
    emit_generation_event("status", message=f"正在按补充内容重新分析「{existing['name']}」…")
    artifact = await generate(agents.CHARACTER_TEMPLATE_CHAT, context, payload)
    updated = artifact.template.model_dump(mode="json") if artifact.template else {}
    if not updated:
        raise HTTPException(502, "模型没有返回更新后的角色模板，未保存")
    merged = _draft_fields(existing)
    provided = set(artifact.template.model_fields_set) if artifact.template else set()
    for key, value in updated.items():
        if key == "factions":
            if key in provided:
                merged[key] = value
        elif key in {"role_position", "role_functions", "lead_candidate", "category"}:
            if key in provided and value not in (None, "", [], {}):
                merged[key] = value
        elif value not in (None, "", [], {}):
            merged[key] = value
    # 扩展只补充内容，不改变模板的身份键（名称与来源）。
    merged["name"] = existing["name"]
    merged["source"] = existing["source"]
    item = await run_in_threadpool(
        template_db.update_template, engine, account_id, template_id, merged)
    if not item:
        raise HTTPException(404, "角色模板不存在或不属于当前账号")
    await _sync_after_character_save(engine, account_id, [(item["name"], item["source"])], payload)
    return {"template": item, "reply": artifact.reply}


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


@router.post("/analyze/tasks", status_code=202, summary="后台分析角色模板并自动保存")
async def start_character_template_analysis(payload: CharacterTemplateAnalyzeRequest,
                                            account: CurrentAccount, engine: Database):
    character = payload.character.strip()
    work = payload.work.strip()
    genre = payload.genre.strip()
    return generation_jobs.store.start(
        account_id=account.id, key=f"character-template:{uuid4().hex}",
        kind="character_template", title=f"角色模板分析 · {character}",
        request=payload.model_dump(mode="json"),
        operation=retry_operation(lambda: _analyze_and_save_character(
            engine, account.id, character, work, genre, payload)),
    ).summary()


@router.post("/analyze/batch/tasks", status_code=202, summary="批量后台分析角色模板")
async def start_character_template_batch(payload: CharacterTemplateBatchAnalyzeRequest,
                                         account: CurrentAccount, engine: Database):
    return generation_jobs.store.start(
        account_id=account.id, key=f"character-template-batch:{uuid4().hex}",
        kind="character_template_batch", title=f"角色模板批量分析 · {len(payload.items)} 条",
        request=payload.model_dump(mode="json"),
        operation=lambda: _batch_analyze_characters(payload.items, payload, account, engine),
    ).summary()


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
    provided = set(artifact.template.model_fields_set) if artifact.template else set()
    # 模型偶尔只返回本轮改动/空 template；保留旧字段并合并非空值，避免右侧总结被清空。
    for key, value in updated.items():
        if key == "factions":
            if key in provided:
                base[key] = value
        elif key in {"role_position", "role_functions", "lead_candidate", "category"}:
            if key in provided and value not in (None, "", [], {}):
                base[key] = value
        elif value not in (None, "", [], {}):
            base[key] = value
    return {"reply": artifact.reply, "template": base or None}


@router.post("/{template_id}/extend/tasks", status_code=202,
             summary="后台按补充内容重新分析并更新角色模板")
async def start_character_template_extension(template_id: int,
                                             payload: CharacterTemplateExtendRequest,
                                             account: CurrentAccount, engine: Database):
    existing = await run_in_threadpool(template_db.get_template, engine, account.id, template_id)
    if not existing:
        raise HTTPException(404, "角色模板不存在或不属于当前账号")
    return generation_jobs.store.start(
        account_id=account.id, key=f"character-template-extend:{template_id}:{uuid4().hex}",
        kind="character_template_extend", title=f"扩展角色模板 · {existing['name']}",
        request={**payload.model_dump(mode="json"), "template_id": template_id},
        operation=retry_operation(lambda: _extend_character(engine, account.id, template_id, payload)),
    ).summary()


@router.post("", summary="保存选中的角色模板")
async def save_character_templates(payload: CharacterTemplateSaveRequest,
                                   account: CurrentAccount, engine: Database):
    rows, created, updated = await run_in_threadpool(
        template_db.save_templates, engine, account.id,
        [item.model_dump() for item in payload.templates])
    await _sync_after_character_save(
        engine, account.id, [(item.name, item.source) for item in payload.templates])
    summary = f"新增 {created} 个，更新 {updated} 个已有模板。"
    return {"items": rows, "created": created, "updated": updated, "summary": summary}


@router.put("/{template_id}", summary="更新已有角色模板")
async def update_character_template(template_id: int, payload: CharacterTemplateDraft,
                                    account: CurrentAccount, engine: Database):
    item = await run_in_threadpool(
        template_db.update_template, engine, account.id, template_id, payload.model_dump(mode="json"))
    if not item:
        raise HTTPException(404, "角色模板不存在或不属于当前账号")
    await _sync_after_character_save(engine, account.id, [(item["name"], item["source"])])
    return {"item": item}


@router.patch("/{template_id}", summary="设置角色模板共享状态或角色分类")
async def patch_character_template(template_id: int, payload: CharacterTemplatePatchRequest,
                                   account: CurrentAccount, engine: Database):
    fields = payload.model_fields_set
    item = None
    if payload.shared is not None:
        item = await run_in_threadpool(
            template_db.set_template_shared, engine, account.id, template_id, payload.shared)
        if not item:
            raise HTTPException(404, "角色模板不存在或不属于当前账号")
    if any(key in fields for key in ("role_position", "role_functions", "lead_candidate")):
        if payload.role_position is not None and payload.role_position not in ROLE_POSITIONS:
            raise HTTPException(
                422, "角色定位只能是：主角 / 核心角色 / 配角 / 背景群像")
        if payload.role_functions is not None:
            invalid = [value for value in payload.role_functions if value not in ROLE_FUNCTIONS]
            if invalid:
                raise HTTPException(422, f"功能标签不支持：{'、'.join(invalid)}")
        existing = await run_in_threadpool(template_db.get_template, engine, account.id, template_id)
        if not existing:
            raise HTTPException(404, "角色模板不存在或不属于当前账号")
        role_position = payload.role_position if payload.role_position is not None else existing["role_position"]
        role_functions = payload.role_functions if payload.role_functions is not None else existing["role_functions"]
        lead_candidate = payload.lead_candidate if payload.lead_candidate is not None else existing["lead_candidate"]
        item = await run_in_threadpool(
            template_db.set_template_classification, engine, account.id, template_id,
            role_position, role_functions, lead_candidate)
        if not item:
            raise HTTPException(404, "角色模板不存在或不属于当前账号")
    if item is None:
        raise HTTPException(422, "没有可更新的字段")
    return {"item": item}


@router.delete("/{template_id}", status_code=204, summary="删除角色模板")
async def delete_character_template(template_id: int, account: CurrentAccount, engine: Database):
    existing = await run_in_threadpool(template_db.get_template, engine, account.id, template_id)
    removed = await run_in_threadpool(template_db.delete_template, engine, account.id, template_id)
    if not removed:
        raise HTTPException(404, "角色模板不存在")
    if existing:
        await run_in_threadpool(remove_character_links, engine, account.id,
                                existing["name"], existing["source"])
    return None
