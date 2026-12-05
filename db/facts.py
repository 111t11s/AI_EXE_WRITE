"""设定与事实词典：跨章节不能改口的硬事实（数字、时间线、物品归属、承诺）。"""

from sqlalchemy import (BigInteger, Column, DateTime, Integer, String, Table, Text, select,
                        update)
from sqlalchemy.dialects.mysql import BIGINT, LONGTEXT

from db.accounts import account_id_type, metadata, utcnow


id_type = BigInteger().with_variant(BIGINT(unsigned=True), "mysql").with_variant(Integer, "sqlite")
LONG_TYPE = Text().with_variant(LONGTEXT(), "mysql")
CATEGORIES = {"number": "数字", "timeline": "时间线", "item": "物品归属",
              "term": "设定名词", "promise": "承诺与代价", "other": "其他"}

fact = Table(
    "novel_fact", metadata,
    Column("id", id_type, primary_key=True, autoincrement=True),
    Column("project_id", id_type, nullable=False, index=True),
    Column("name", String(200), nullable=False),
    Column("category", String(32), nullable=False, default="number"),
    Column("value", String(500), nullable=False, default=""),
    Column("first_chapter", id_type, nullable=True),
    Column("known", String(1000), nullable=False, default=""),
    Column("truth", LONG_TYPE, nullable=True),
    Column("reveal_chapter", id_type, nullable=True),
    Column("status", String(16), nullable=False, default="active"),
    Column("source", String(16), nullable=False, default="chapter"),
    Column("created_at", DateTime, default=utcnow),
    Column("updated_at", DateTime, default=utcnow, onupdate=utcnow),
)


def normalize_category(value: str | None) -> str:
    text = (value or "").strip()
    if text in CATEGORIES:
        return text
    for key, label in CATEGORIES.items():
        if text == label:
            return key
    return "other"


def list_active(engine, project_id: int, limit: int = 60) -> list[dict]:
    """注入提示词的词典条目：只取仍有效的事实，按首现章排序。"""
    with engine.connect() as connection:
        rows = connection.execute(select(fact).where(
            fact.c.project_id == project_id,
            fact.c.status != "abandoned",
        ).order_by(fact.c.first_chapter, fact.c.id).limit(limit)).mappings().all()
    return [{key: row[key] for key in ("id", "name", "category", "value", "known", "status")}
            for row in rows]


def save_facts(engine, project_id: int, chapter_number: int, items) -> int:
    """把本章新出现的事实登记进词典；同名事实保留首次登记，不覆盖。"""
    saved = 0
    with engine.begin() as connection:
        names = {row[0] for row in connection.execute(select(fact.c.name).where(
            fact.c.project_id == project_id)).all()}
        for item in items:
            name = (getattr(item, "name", "") or "").strip()[:200]
            if not name or name in names:
                continue
            connection.execute(fact.insert().values(
                project_id=project_id, name=name,
                category=normalize_category(getattr(item, "category", None)),
                value=(getattr(item, "value", "") or "").strip()[:500],
                first_chapter=chapter_number, known=(getattr(item, "value", "") or "").strip()[:1000],
                status="active", source="chapter"))
            names.add(name)
            saved += 1
    return saved


def delete_for_project(engine, project_id: int) -> None:
    with engine.begin() as connection:
        connection.execute(fact.delete().where(fact.c.project_id == project_id))


def set_status(engine, fact_id: int, status: str) -> None:
    with engine.begin() as connection:
        connection.execute(update(fact).where(fact.c.id == fact_id).values(
            status=status, updated_at=utcnow()))
