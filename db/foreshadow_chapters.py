"""伏笔在章节规划中的跨章埋设链路。"""

from sqlalchemy import (BigInteger, Column, ForeignKey, Integer, Table, UniqueConstraint, select)
from sqlalchemy.dialects.mysql import BIGINT

from db.accounts import metadata


id_type = BigInteger().with_variant(BIGINT(unsigned=True), "mysql").with_variant(Integer, "sqlite")
foreshadow_chapter = Table(
    "novel_foreshadow_chapter", metadata,
    Column("id", id_type, primary_key=True, autoincrement=True),
    Column("foreshadow_id", id_type, ForeignKey("novel_foreshadow.id", ondelete="CASCADE"), nullable=False),
    Column("chapter_id", id_type, ForeignKey("novel_chapter.id", ondelete="CASCADE"), nullable=False),
    Column("sort_order", Integer, nullable=False, default=1),
    UniqueConstraint("foreshadow_id", "chapter_id", name="uk_foreshadow_chapter"),
)


def chapters_for(engine, project_id: int, foreshadow_id: int) -> list[dict]:
    from api.novel_tables import tables
    chapter = tables["novel_chapter"]
    with engine.begin() as connection:
        rows = connection.execute(select(chapter.c.id, chapter.c.chapter_number).where(
            chapter.c.id.in_(select(foreshadow_chapter.c.chapter_id).where(
                foreshadow_chapter.c.foreshadow_id == foreshadow_id)),
            chapter.c.project_id == project_id,
        ).order_by(chapter.c.chapter_number)).mappings()
        return [{"chapter_id": row["id"], "chapter_number": row["chapter_number"]} for row in rows]
