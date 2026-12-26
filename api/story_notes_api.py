"""伏笔与杂记的项目级查询、手工补充接口。"""

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, select
from starlette.concurrency import run_in_threadpool

from api.account_api import CurrentAccount
from api.database import Database, transaction
from api.novel_schemas import RowId
from api.novel_tables import tables
from api.ownership import require_resource
from api.writing_schemas import ForeshadowCreate, MiscNoteCreate, MiscNoteUpdate
from db import foreshadows as foreshadow_db
from db import misc_notes as misc_db
from db.foreshadow_chapters import foreshadow_chapter


router = APIRouter(prefix="/writing", tags=["伏笔与杂记"])
FORESHADOW_CATEGORIES = {
    "identity": "身份秘密", "treasure": "秘宝奇物", "event": "事件真相",
    "relationship": "关系伏笔", "ability": "能力来历", "world": "世界规则",
    "prophecy": "预言征兆", "debt": "人情仇恨", "location": "地点秘密", "other": "其他",
}
FORESHADOW_STATUSES = {"planned": "待预埋", "planted": "已预埋", "consumed": "已消费", "abandoned": "已废弃"}
FORESHADOW_LEVELS = {"short": "短期伏笔", "volume": "卷级伏笔", "book": "全书级伏笔"}
MISC_TYPES = {
    "event": "关键事件", "item": "独特物品", "beast": "灵兽",
    "passerby": "路人角色", "technique": "功法技能", "location": "地点场所", "custom": "其他",
}
MISC_SCOPES = {"volume": "卷级杂记", "global": "全局杂记"}


def _labels(engine, project_id: int):
    outline, volume, chapter = tables["novel_outline"], tables["novel_outline_volume"], tables["novel_chapter"]
    with transaction(engine) as connection:
        outlines = {row["id"]: row["version_no"] for row in connection.execute(
            select(outline.c.id, outline.c.version_no).where(outline.c.project_id == project_id)).mappings()}
        volumes = {row["id"]: (row["volume_number"], row["title"]) for row in connection.execute(
            select(volume.c.id, volume.c.volume_number, volume.c.title).where(
                volume.c.outline_id.in_(outlines.keys()) if outlines else False)).mappings()} if outlines else {}
        chapters = {row["id"]: row["chapter_number"] for row in connection.execute(
            select(chapter.c.id, chapter.c.chapter_number).where(chapter.c.project_id == project_id)).mappings()}
    return outlines, volumes, chapters


def _book_progress(engine, project_id: int) -> float:
    """已写正文的章节进度，用于限制全书级伏笔的新增。"""
    project, chapter = tables["novel_project"], tables["novel_chapter"]
    with transaction(engine) as connection:
        target = int(connection.scalar(select(project.c.target_word_count).where(
            project.c.id == project_id)) or 0)
        written = connection.scalar(select(
            func.max(chapter.c.chapter_number)).where(
            chapter.c.project_id == project_id, chapter.c.content != "")) or 0
    total = max(1, (target + 2999) // 3000) if target else max(1, int(written))
    return float(written) / total if total else 0.0


def _foreshadow_spans(engine, project_id: int):
    chapter = tables["novel_chapter"]
    with transaction(engine) as connection:
        rows = connection.execute(select(
            foreshadow_chapter.c.foreshadow_id, chapter.c.chapter_number).join(
            chapter, chapter.c.id == foreshadow_chapter.c.chapter_id).where(
            chapter.c.project_id == project_id).order_by(
            foreshadow_chapter.c.foreshadow_id, chapter.c.chapter_number)).mappings()
        spans = {}
        for row in rows:
            spans.setdefault(int(row["foreshadow_id"]), []).append(int(row["chapter_number"]))
        return spans


def _foreshadow_item(item, outlines, volumes, chapters, spans=None):
    numbers = (spans or {}).get(int(item["id"]), [])
    span_label = (f"第 {numbers[0]}—{numbers[-1]} 章（跨章埋设）" if len(numbers) > 1
                  else f"第 {numbers[0]} 章" if numbers else "")
    return {**item,
            "category_label": FORESHADOW_CATEGORIES.get(item["category"], item["category"]),
            "level_label": FORESHADOW_LEVELS.get(item.get("level") or "book", item.get("level") or "book"),
            "status_label": FORESHADOW_STATUSES.get(item["status"], item["status"]),
            "target_volume_label": (f"第 {volumes[item['target_volume_id']][0]} 卷 · {volumes[item['target_volume_id']][1]}"
                                    if item.get("target_volume_id") in volumes else ""),
            "planted_outline_label": f"大纲 v{outlines[item['planted_outline_id']]}" if item.get("planted_outline_id") in outlines else "",
            "planted_volume_label": (f"第 {volumes[item['planted_volume_id']][0]} 卷 · {volumes[item['planted_volume_id']][1]}"
                                     if item.get("planted_volume_id") in volumes else ""),
            "planted_chapter_label": f"第 {chapters[item['planted_chapter_id']]} 章" if item.get("planted_chapter_id") in chapters else "",
            "planted_chapter_span_label": span_label,
            "consumed_outline_label": f"大纲 v{outlines[item['consumed_outline_id']]}" if item.get("consumed_outline_id") in outlines else "",
            "consumed_volume_label": (f"第 {volumes[item['consumed_volume_id']][0]} 卷 · {volumes[item['consumed_volume_id']][1]}"
                                      if item.get("consumed_volume_id") in volumes else ""),
            "consumed_chapter_label": f"第 {chapters[item['consumed_chapter_id']]} 章" if item.get("consumed_chapter_id") in chapters else ""}


def _misc_item(item, chapters, volumes=None):
    volume = (volumes or {}).get(item.get("volume_id"))
    return {**item, "type_label": MISC_TYPES.get(item["note_type"], item["note_type"]),
            "scope_label": MISC_SCOPES.get(item.get("scope") or "global", item.get("scope") or "global"),
            "volume_label": (f"第 {volume[0]} 卷 · {volume[1]}" if volume else ""),
            "first_chapter_label": f"第 {chapters[item['first_chapter_id']]} 章" if item.get("first_chapter_id") in chapters else "",
            "last_chapter_label": f"第 {chapters[item['last_chapter_id']]} 章" if item.get("last_chapter_id") in chapters else ""}


@router.get("/projects/{project_id}/foreshadows", summary="分页查询伏笔")
async def list_foreshadows(project_id: RowId, user: CurrentAccount, engine: Database,
                           page: int = Query(default=1, ge=1), page_size: int = Query(default=8, ge=1, le=30),
                           status: str = Query(default="all"), category: str = Query(default="all"),
                           level: str = Query(default="all")):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    if status != "all" and status not in FORESHADOW_STATUSES:
        raise HTTPException(422, "伏笔状态不支持")
    if level != "all" and level not in FORESHADOW_LEVELS:
        raise HTTPException(422, "伏笔分级不支持")
    result = await run_in_threadpool(
        foreshadow_db.list_page, engine, project_id, page, page_size, status, category, level)
    outlines, volumes, chapters = await run_in_threadpool(_labels, engine, project_id)
    spans = await run_in_threadpool(_foreshadow_spans, engine, project_id)
    result["items"] = [_foreshadow_item(row, outlines, volumes, chapters, spans) for row in result["items"]]
    result["categories"] = FORESHADOW_CATEGORIES
    result["statuses"] = FORESHADOW_STATUSES
    result["levels"] = FORESHADOW_LEVELS
    return result


@router.get("/projects/{project_id}/foreshadows/available", summary="查询可用于新大纲的伏笔")
async def available_foreshadows(project_id: RowId, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    items = await run_in_threadpool(foreshadow_db.available, engine, project_id)
    return {"items": [{**item, "category_label": FORESHADOW_CATEGORIES.get(item["category"], item["category"]),
                       "level_label": FORESHADOW_LEVELS.get(item.get("level") or "book",
                                                             item.get("level") or "book")}
                      for item in items], "categories": FORESHADOW_CATEGORIES}


@router.get("/projects/{project_id}/foreshadows/{foreshadow_id}", summary="查看伏笔详情")
async def get_foreshadow(project_id: RowId, foreshadow_id: int, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    item = await run_in_threadpool(foreshadow_db.get, engine, project_id, foreshadow_id)
    if item is None:
        raise HTTPException(404, "伏笔不存在")
    outlines, volumes, chapters = await run_in_threadpool(_labels, engine, project_id)
    spans = await run_in_threadpool(_foreshadow_spans, engine, project_id)
    return _foreshadow_item(item, outlines, volumes, chapters, spans)


@router.post("/projects/{project_id}/foreshadows", status_code=201, summary="手工新增伏笔")
async def create_foreshadow(project_id: RowId, payload: ForeshadowCreate,
                            user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    _, volumes, _ = await run_in_threadpool(_labels, engine, project_id)
    if payload.level == "volume" and payload.target_volume_id not in volumes:
        raise HTTPException(422, "卷级伏笔必须选择当前作品的目标卷")
    if payload.target_volume_id is not None and payload.target_volume_id not in volumes:
        raise HTTPException(422, "目标卷不属于当前作品")
    if payload.level == "book" and await run_in_threadpool(_book_progress, engine, project_id) > 0.7:
        raise HTTPException(422, "全书级伏笔只允许在全书前 70% 预埋")
    foreshadow_id = await run_in_threadpool(
        foreshadow_db.create, engine, project_id, {**payload.model_dump(), "source": "preset"})
    item = await run_in_threadpool(foreshadow_db.get, engine, project_id, foreshadow_id)
    outlines, volumes, chapters = await run_in_threadpool(_labels, engine, project_id)
    spans = await run_in_threadpool(_foreshadow_spans, engine, project_id)
    return _foreshadow_item(item, outlines, volumes, chapters, spans)


@router.get("/projects/{project_id}/misc-notes", summary="分页查询杂记")
async def list_misc_notes(project_id: RowId, user: CurrentAccount, engine: Database,
                          page: int = Query(default=1, ge=1), page_size: int = Query(default=8, ge=1, le=30),
                          note_type: str = Query(default="all"), scope: str = Query(default="all"),
                          volume_id: int | None = Query(default=None, ge=1)):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    if note_type != "all" and note_type not in MISC_TYPES:
        raise HTTPException(422, "杂记分类不支持")
    if scope != "all" and scope not in MISC_SCOPES:
        raise HTTPException(422, "杂记范围不支持")
    result = await run_in_threadpool(
        misc_db.list_page, engine, project_id, page, page_size, note_type, scope, volume_id)
    _, volumes, chapters = await run_in_threadpool(_labels, engine, project_id)
    result["items"] = [_misc_item(row, chapters, volumes) for row in result["items"]]
    result["types"] = MISC_TYPES
    result["scopes"] = MISC_SCOPES
    result["type_counts"] = result.get("type_counts", {})
    result["scope_counts"] = result.get("scope_counts", {})
    return result


@router.patch("/projects/{project_id}/misc-notes/{note_id}", summary="修改杂记分类")
async def update_misc_note(project_id: RowId, note_id: int, payload: MiscNoteUpdate,
                           user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    current = await run_in_threadpool(misc_db.get, engine, project_id, note_id)
    if current is None:
        raise HTTPException(404, "杂记不存在")
    updates = {}
    for field in ("note_type", "scope", "volume_id", "title", "summary", "details", "manual_override"):
        value = getattr(payload, field, None)
        if value is not None:
            updates[field] = value
    scope = updates.get("scope", current.get("scope") or "global")
    volume_id = updates.get("volume_id", current.get("volume_id"))
    if scope == "global":
        updates["volume_id"] = None
    elif volume_id is None:
        raise HTTPException(422, "卷级杂记必须选择所属卷")
    elif volume_id is not None:
        _, volumes, _ = await run_in_threadpool(_labels, engine, project_id)
        if volume_id not in volumes:
            raise HTTPException(422, "杂记所属卷不属于当前作品")
    if updates:
        updates["manual_override"] = True
    ok = await run_in_threadpool(misc_db.update_note, engine, project_id, note_id, updates)
    if not ok:
        raise HTTPException(404, "杂记不存在")
    item = await run_in_threadpool(misc_db.get, engine, project_id, note_id)
    _, volumes, chapters = await run_in_threadpool(_labels, engine, project_id)
    return _misc_item(item, chapters, volumes)


@router.get("/projects/{project_id}/misc-notes/{note_id}", summary="查看杂记详情")
async def get_misc_note(project_id: RowId, note_id: int, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    item = await run_in_threadpool(misc_db.get, engine, project_id, note_id)
    if item is None:
        raise HTTPException(404, "杂记不存在")
    _, volumes, chapters = await run_in_threadpool(_labels, engine, project_id)
    return _misc_item(item, chapters, volumes)


@router.post("/projects/{project_id}/misc-notes", status_code=201, summary="手工新增杂记")
async def create_misc_note(project_id: RowId, payload: MiscNoteCreate,
                           user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    if payload.scope == "volume":
        if payload.volume_id is None:
            raise HTTPException(422, "卷级杂记必须选择所属卷")
        _, volumes, _ = await run_in_threadpool(_labels, engine, project_id)
        if payload.volume_id not in volumes:
            raise HTTPException(422, "杂记所属卷不属于当前作品")
    note_id = await run_in_threadpool(misc_db.create, engine, project_id, {**payload.model_dump(), "source": "manual"})
    item = await run_in_threadpool(misc_db.get, engine, project_id, note_id)
    _, volumes, chapters = await run_in_threadpool(_labels, engine, project_id)
    return _misc_item(item, chapters, volumes)
