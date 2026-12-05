"""TXT 导入：解析书籍详情与章节，一键建成小说项目。

两步：`POST /writing/imports/preview` 只解析预览（不写库），
`POST /writing/imports` 建项目 + 大纲 + 分卷 + 章节（正文直接落库，状态 draft）。
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import insert
from starlette.concurrency import run_in_threadpool

from api.account_api import CurrentAccount
from api.database import Database, transaction
from api.novel_schemas import ChapterCreate, OutlineCreate, OutlineVolumeCreate, ProjectCreate
from api.novel_tables import tables
from api.txt_import import parse_novel, summarize, text_length

router = APIRouter(prefix="/writing", tags=["小说导入"])

MAX_TEXT_CHARS = 25_000_000
CHAPTER_INSERT_BATCH = 200


class ImportTextRequest(BaseModel):
    filename: str = Field(default="", max_length=260)
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)


class ImportRequest(ImportTextRequest):
    title: str | None = Field(default=None, max_length=200)
    author: str | None = Field(default=None, max_length=120)
    genre: str = Field(default="其他", min_length=1, max_length=80)
    setting: str = Field(default="待补充", min_length=1, max_length=500)
    tone: str = Field(default="自然", min_length=1, max_length=200)
    target_length: str = Field(default="长篇", min_length=1, max_length=120)
    protagonist_goal: str = Field(default="待补充", min_length=1, max_length=500)


def parse_or_422(text: str, filename: str) -> dict:
    try:
        return parse_novel(text, filename)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/imports/preview", summary="解析 TXT 并预览书籍详情与章节（不写库）")
async def preview_import(payload: ImportTextRequest, user: CurrentAccount):
    parsed = await run_in_threadpool(parse_or_422, payload.text, payload.filename)
    return summarize(parsed)


def create_project_from_text(engine, account_id: int, payload: ImportRequest) -> dict:
    parsed = parse_or_422(payload.text, payload.filename)
    title = (payload.title or parsed["title"]).strip()[:200] or "未命名小说"
    author = (payload.author if payload.author is not None else parsed["author"]).strip()[:120]
    intro = (parsed["intro"] or "").strip()
    chapters = [row for volume in parsed["volumes"] for row in volume["chapters"]]
    if not chapters:
        raise HTTPException(422, "没有可导入的章节")
    project_table = tables["novel_project"]
    outline_table = tables["novel_outline"]
    volume_table = tables["novel_outline_volume"]
    chapter_table = tables["novel_chapter"]
    project_values = ProjectCreate(
        title=title, author=author, genre=payload.genre, setting=payload.setting, tone=payload.tone,
        target_length=payload.target_length, target_word_count=parsed["total_chars"],
        premise=intro or None, protagonist_goal=payload.protagonist_goal, status="writing",
    ).model_dump()
    with transaction(engine) as connection:
        project_id = connection.execute(insert(project_table).values(
            account_id=account_id, **project_values)).lastrowid
        outline_values = OutlineCreate(
            project_id=project_id, version_no=1, status="active",
            summary=(intro[:1000] or "由 TXT 导入的正文"), central_conflict="待补充",
        ).model_dump()
        outline_id = connection.execute(insert(outline_table).values(**outline_values)).lastrowid
        for volume in parsed["volumes"]:
            numbers = [row["chapter_number"] for row in volume["chapters"]]
            volume_values = OutlineVolumeCreate(
                outline_id=outline_id, volume_number=volume["volume_number"], title=volume["title"],
                summary="由 TXT 导入的正文", planned_chapter_start=min(numbers),
                planned_chapter_end=max(numbers),
            ).model_dump()
            volume_id = connection.execute(insert(volume_table).values(**volume_values)).lastrowid
            rows = [ChapterCreate(
                project_id=project_id, volume_id=volume_id, chapter_number=row["chapter_number"],
                title=row["title"][:200], summary=row["content"][:120],
                actual_summary=row["content"][:120], content=row["content"],
                word_count=text_length(row["content"]), status="draft",
            ).model_dump() for row in volume["chapters"]]
            # 整本导入可能有几千章，按批写，避免一次语句参数过多、包过大。
            for start in range(0, len(rows), CHAPTER_INSERT_BATCH):
                connection.execute(insert(chapter_table), rows[start:start + CHAPTER_INSERT_BATCH])
    return {"project_id": project_id, "outline_id": outline_id, "title": title, "author": author,
            "chapter_count": len(chapters), "word_count": parsed["total_chars"],
            "volumes": [{"volume_number": volume["volume_number"], "title": volume["title"],
                         "chapter_count": len(volume["chapters"])} for volume in parsed["volumes"]],
            "warnings": parsed["warnings"]}


@router.post("/imports", status_code=201, summary="把 TXT 导入为小说项目（正文按章保存）")
async def import_novel(payload: ImportRequest, user: CurrentAccount, engine: Database):
    return await run_in_threadpool(create_project_from_text, engine, user.id, payload)
