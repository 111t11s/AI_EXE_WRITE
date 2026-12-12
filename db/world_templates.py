"""账号级世界观模板库：对话整理世界规则、力量代价与地理结构。"""

from datetime import datetime, timezone

from sqlalchemy import (BigInteger, Column, DateTime, ForeignKey, Integer, MetaData, String, Table, Text,
                        UniqueConstraint, delete, insert, select)
from sqlalchemy.dialects.mysql import BIGINT

from api.database import transaction


metadata = MetaData()
id_type = BigInteger().with_variant(BIGINT(unsigned=True), "mysql").with_variant(Integer, "sqlite")
account_type = id_type
Table("app_account", metadata, Column("id", account_type, primary_key=True))

world_template = Table(
    "app_world_template", metadata,
    Column("id", id_type, primary_key=True, autoincrement=True),
    Column("account_id", account_type, ForeignKey("app_account.id", ondelete="CASCADE"),
           nullable=False, index=True),
    Column("name", String(160), nullable=False),
    Column("source", String(200), nullable=False, default=""),
    Column("genre", String(40), nullable=False, default=""),
    Column("era", Text, nullable=False, default=""),
    Column("main_regions", Text, nullable=False, default=""),
    Column("civilization_level", Text, nullable=False, default=""),
    Column("core_concept", Text, nullable=False, default=""),
    Column("special_feature", Text, nullable=False, default=""),
    Column("allowed", Text, nullable=False, default=""),
    Column("forbidden", Text, nullable=False, default=""),
    Column("power_core", Text, nullable=False, default=""),
    Column("use_conditions", Text, nullable=False, default=""),
    Column("costs", Text, nullable=False, default=""),
    Column("failure_consequences", Text, nullable=False, default=""),
    Column("countermeasures", Text, nullable=False, default=""),
    Column("summary", Text, nullable=False, default=""),
    Column("analysis", Text, nullable=False, default=""),
    Column("created_at", DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)),
    UniqueConstraint("account_id", "name", "source", name="uk_world_template"),
)

FIELDS = ("name", "source", "genre", "era", "main_regions", "civilization_level", "core_concept",
          "special_feature", "allowed", "forbidden", "power_core", "use_conditions", "costs",
          "failure_consequences", "countermeasures", "summary", "analysis")


def _normalize_key(*values) -> str:
    import re
    text = " ".join(str(value or "") for value in values).lower()
    return re.sub(r"[\s\W_]+", "", text)


def _row(row) -> dict:
    data = {"id": row["id"], "account_id": row["account_id"],
            "created_at": row["created_at"].isoformat() if row["created_at"] else ""}
    data.update({field: row[field] for field in FIELDS})
    return data


def list_templates(engine, account_id: int, query: str = "", limit: int = 100) -> list[dict]:
    statement = select(world_template).where(world_template.c.account_id == account_id)
    query = (query or "").strip()
    if query:
        like = f"%{query}%"
        statement = statement.where(world_template.c.name.like(like) |
                                    world_template.c.source.like(like) |
                                    world_template.c.genre.like(like))
    statement = statement.order_by(world_template.c.created_at.desc(),
                                   world_template.c.id.desc()).limit(max(1, min(int(limit), 200)))
    with transaction(engine) as connection:
        rows = connection.execute(statement).mappings().all()
    return [_row(row) for row in rows]


def save_templates(engine, account_id: int, templates: list[dict]) -> tuple[list[dict], int, int]:
    created = updated = 0
    with transaction(engine) as connection:
        existing_rows = connection.execute(select(world_template).where(
            world_template.c.account_id == account_id)).mappings().all()
        by_key = {_normalize_key(row["name"], row["source"]): row["id"] for row in existing_rows}
        for item in templates:
            name = str(item.get("name") or "").strip()[:160]
            source = str(item.get("source") or "").strip()[:200]
            if not name:
                continue
            values = {field: str(item.get(field) or "").strip() for field in FIELDS
                      if field not in ("name", "source")}
            values["name"] = name
            values["source"] = source
            values["genre"] = str(item.get("genre") or "").strip()[:40]
            key = _normalize_key(name, source)
            existing = by_key.get(key)
            if existing is None:
                existing = connection.execute(insert(world_template).values(
                    account_id=account_id, **values)).inserted_primary_key[0]
                by_key[key] = existing
                created += 1
            else:
                connection.execute(world_template.update().where(
                    world_template.c.id == existing).values(**values))
                updated += 1
    return list_templates(engine, account_id, limit=200), created, updated


def delete_template(engine, account_id: int, template_id: int) -> bool:
    with transaction(engine) as connection:
        result = connection.execute(delete(world_template).where(
            world_template.c.id == template_id,
            world_template.c.account_id == account_id))
    return bool(result.rowcount)
