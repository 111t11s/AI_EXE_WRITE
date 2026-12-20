"""账号级势力模板库：整理宗门、家族、王朝、组织等势力结构。"""

import json
from datetime import datetime, timezone

from sqlalchemy import (BigInteger, Column, DateTime, ForeignKey, Integer, MetaData, String, Table, Text,
                        UniqueConstraint, delete, insert, select)
from sqlalchemy.dialects.mysql import BIGINT

from api.database import transaction
from core.faction_alignment import ALIGNMENT_VALUES, BEHAVIOR_VALUES


metadata = MetaData()
id_type = BigInteger().with_variant(BIGINT(unsigned=True), "mysql").with_variant(Integer, "sqlite")
account_type = id_type
Table("app_account", metadata, Column("id", account_type, primary_key=True))

faction_template = Table(
    "app_faction_template", metadata,
    Column("id", id_type, primary_key=True, autoincrement=True),
    Column("account_id", account_type, ForeignKey("app_account.id", ondelete="CASCADE"),
           nullable=False, index=True),
    Column("name", String(160), nullable=False),
    Column("source", String(200), nullable=False, default=""),
    Column("genre", String(40), nullable=False, default=""),
    Column("faction_type", String(20), nullable=False, default="其他"),
    Column("alignment", String(20), nullable=False, default=""),
    Column("behavior", String(16), nullable=False, default=""),
    Column("goal", Text, nullable=False, default=""),
    Column("doctrine", Text, nullable=False, default=""),
    Column("resources", Text, nullable=False, default=""),
    Column("territory", Text, nullable=False, default=""),
    Column("structure", Text, nullable=False, default=""),
    Column("history", Text, nullable=False, default=""),
    Column("allies", Text, nullable=False, default=""),
    Column("enemies", Text, nullable=False, default=""),
    Column("conflict", Text, nullable=False, default=""),
    Column("summary", Text, nullable=False, default=""),
    Column("members", Text, nullable=False, default="[]"),
    Column("analysis", Text, nullable=False, default=""),
    Column("created_at", DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)),
    UniqueConstraint("account_id", "name", "source", name="uk_faction_template"),
)

FIELDS = ("name", "source", "genre", "faction_type", "alignment", "behavior", "goal", "doctrine", "resources", "territory",
          "structure", "history", "allies", "enemies", "conflict", "summary", "members", "analysis")
TYPES = {"宗门", "家族", "王朝", "组织", "商盟", "军队", "其他"}


def _load_members(value) -> list[str]:
    try:
        data = json.loads(value or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    result, seen = [], set()
    for raw in data:
        name = str(raw or "").strip()[:160]
        if name and name not in seen:
            seen.add(name)
            result.append(name)
        if len(result) >= 60:
            break
    return result


def _clean_members(value) -> list[str]:
    if not isinstance(value, list):
        return []
    result, seen = [], set()
    for raw in value:
        name = str(raw or "").strip()[:160]
        if name and name not in seen:
            seen.add(name)
            result.append(name)
        if len(result) >= 60:
            break
    return result


def _normalize_key(*values) -> str:
    import re
    text = " ".join(str(value or "") for value in values).lower()
    return re.sub(r"[\s\W_]+", "", text)


def _row(row) -> dict:
    data = {"id": row["id"], "account_id": row["account_id"],
            "created_at": row["created_at"].isoformat() if row["created_at"] else ""}
    data.update({field: row[field] for field in FIELDS if field != "members"})
    data["members"] = _load_members(row["members"])
    return data


def list_templates(engine, account_id: int, query: str = "", limit: int = 100) -> list[dict]:
    statement = select(faction_template).where(faction_template.c.account_id == account_id)
    query = (query or "").strip()
    if query:
        like = f"%{query}%"
        statement = statement.where(faction_template.c.name.like(like) |
                                    faction_template.c.source.like(like) |
                                    faction_template.c.faction_type.like(like) |
                                    faction_template.c.alignment.like(like) |
                                    faction_template.c.behavior.like(like))
    statement = statement.order_by(faction_template.c.created_at.desc(),
                                   faction_template.c.id.desc()).limit(max(1, min(int(limit), 200)))
    with transaction(engine) as connection:
        rows = connection.execute(statement).mappings().all()
    return [_row(row) for row in rows]


def save_templates(engine, account_id: int, templates: list[dict]) -> tuple[list[dict], int, int]:
    created = updated = 0
    with transaction(engine) as connection:
        existing_rows = connection.execute(select(faction_template).where(
            faction_template.c.account_id == account_id)).mappings().all()
        by_key = {_normalize_key(row["name"], row["source"]): row["id"] for row in existing_rows}
        for item in templates:
            name = str(item.get("name") or "").strip()[:160]
            source = str(item.get("source") or "").strip()[:200]
            if not name:
                continue
            values = {field: str(item.get(field) or "").strip() for field in FIELDS
                      if field not in ("name", "source", "faction_type", "alignment", "behavior", "members")}
            values["name"] = name
            values["source"] = source
            values["genre"] = str(item.get("genre") or "").strip()[:40]
            values["faction_type"] = item.get("faction_type") if item.get("faction_type") in TYPES else "其他"
            values["alignment"] = item.get("alignment") if item.get("alignment") in ALIGNMENT_VALUES else ""
            values["behavior"] = item.get("behavior") if item.get("behavior") in BEHAVIOR_VALUES else ""
            values["members"] = json.dumps(_clean_members(item.get("members")), ensure_ascii=False)
            key = _normalize_key(name, source)
            existing = by_key.get(key)
            if existing is None:
                existing = connection.execute(insert(faction_template).values(
                    account_id=account_id, **values)).inserted_primary_key[0]
                by_key[key] = existing
                created += 1
            else:
                connection.execute(faction_template.update().where(
                    faction_template.c.id == existing).values(**values))
                updated += 1
    return list_templates(engine, account_id, limit=200), created, updated


def delete_template(engine, account_id: int, template_id: int) -> bool:
    with transaction(engine) as connection:
        result = connection.execute(delete(faction_template).where(
            faction_template.c.id == template_id,
            faction_template.c.account_id == account_id))
    return bool(result.rowcount)


def get_template(engine, account_id: int, template_id: int) -> dict | None:
    with transaction(engine) as connection:
        row = connection.execute(select(faction_template).where(
            faction_template.c.id == template_id,
            faction_template.c.account_id == account_id)).mappings().first()
    return _row(row) if row else None


def list_owned_templates(engine, account_id: int, limit: int = 2000) -> list[dict]:
    statement = select(faction_template).where(
        faction_template.c.account_id == account_id
    ).order_by(faction_template.c.created_at.desc(), faction_template.c.id.desc()).limit(max(1, min(int(limit), 2000)))
    with transaction(engine) as connection:
        rows = connection.execute(statement).mappings().all()
    return [_row(row) for row in rows]


def set_members(engine, account_id: int, template_id: int, members) -> bool:
    cleaned = _clean_members(members)
    with transaction(engine) as connection:
        result = connection.execute(faction_template.update().where(
            faction_template.c.id == template_id,
            faction_template.c.account_id == account_id).values(
            members=json.dumps(cleaned, ensure_ascii=False)))
    return bool(result.rowcount)
