"""项目创作统计：正文总字数、已创作章节数、当前大纲分卷数。"""

from fastapi import APIRouter
from sqlalchemy import func, or_, select
from starlette.concurrency import run_in_threadpool

from api.account_api import CurrentAccount
from api.database import Database, transaction
from api.novel_schemas import RowId
from api.novel_tables import tables
from api.ownership import require_resource


router = APIRouter(prefix="/writing", tags=["创作统计"])


def project_stats(engine, project_id: int) -> dict:
    project, chapter = tables["novel_project"], tables["novel_chapter"]
    outline, volume = tables["novel_outline"], tables["novel_outline_volume"]
    with transaction(engine) as connection:
        target_word_count = connection.scalar(select(project.c.target_word_count).where(
            project.c.id == project_id))
        total_words = connection.scalar(select(
            func.coalesce(func.sum(chapter.c.word_count), 0)).where(
            chapter.c.project_id == project_id))
        completed = connection.scalar(select(func.count()).select_from(chapter).where(
            chapter.c.project_id == project_id,
            or_(chapter.c.content != "", chapter.c.word_count > 0)))
        latest_outline_id = connection.scalar(select(func.max(outline.c.id)).where(
            outline.c.project_id == project_id))
        volume_count = connection.scalar(select(func.count()).select_from(volume).where(
            volume.c.outline_id == latest_outline_id)) if latest_outline_id else 0
    return {
        "project_id": project_id,
        "target_word_count": int(target_word_count or 0),
        "total_words": int(total_words or 0),
        "completed_chapters": int(completed or 0),
        "outline_volumes": int(volume_count or 0),
    }


@router.get("/projects/{project_id}/stats", summary="查询项目创作统计")
async def get_project_stats(project_id: RowId, user: CurrentAccount, engine: Database) -> dict:
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    return await run_in_threadpool(project_stats, engine, project_id)
