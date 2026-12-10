"""创作工作台：计划、世界观种子与实体草稿。"""

from __future__ import annotations

import json

from sqlalchemy import (BigInteger, Boolean, Column, DateTime, ForeignKey, Integer, String, Table,
                        Text, func, select, update)
from sqlalchemy.dialects.mysql import BIGINT, LONGTEXT

from db.accounts import account_id_type, metadata, utcnow


id_type = BigInteger().with_variant(BIGINT(unsigned=True), "mysql").with_variant(Integer, "sqlite")
long_type = Text().with_variant(LONGTEXT(), "mysql")

creation_plan = Table(
    "app_creation_plan", metadata,
    Column("id", id_type, primary_key=True, autoincrement=True),
    Column("account_id", account_id_type, ForeignKey("app_account.id", ondelete="CASCADE"), nullable=False),
    Column("project_id", id_type, ForeignKey("novel_project.id", ondelete="CASCADE"), nullable=False, unique=True),
    Column("stage", String(20), nullable=False, default="world_seed"),
    Column("total_word_count", Integer, nullable=False, default=0),
    Column("volume_ratio", String(20), nullable=False, default=""),
    Column("world_seed", long_type, nullable=True),
    Column("created_at", DateTime, nullable=False, default=utcnow),
    Column("updated_at", DateTime, nullable=False, default=utcnow, onupdate=utcnow),
)

creation_entity = Table(
    "app_creation_entity", metadata,
    Column("id", id_type, primary_key=True, autoincrement=True),
    Column("account_id", account_id_type, ForeignKey("app_account.id", ondelete="CASCADE"), nullable=False),
    Column("plan_id", id_type, ForeignKey("app_creation_plan.id", ondelete="CASCADE"), nullable=False),
    Column("kind", String(20), nullable=False),
    Column("name", String(160), nullable=False),
    Column("draft", long_type, nullable=False),
    Column("version", Integer, nullable=False, default=1),
    Column("locked", Boolean, nullable=False, default=False),
    Column("finalized_id", id_type, nullable=True),
    Column("sort_order", Integer, nullable=False, default=0),
    Column("created_at", DateTime, nullable=False, default=utcnow),
    Column("updated_at", DateTime, nullable=False, default=utcnow, onupdate=utcnow),
)


def _load(value):
    if not value:
        return None
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def _plan_row(row) -> dict:
    return {
        "id": int(row["id"]),
        "project_id": int(row["project_id"]),
        "stage": row["stage"],
        "total_word_count": int(row["total_word_count"] or 0),
        "volume_ratio": row["volume_ratio"] or "",
        "world_seed": _load(row["world_seed"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _entity_row(row) -> dict:
    return {
        "id": int(row["id"]),
        "plan_id": int(row["plan_id"]),
        "kind": row["kind"],
        "name": row["name"],
        "draft": _load(row["draft"]) or {},
        "version": int(row["version"] or 1),
        "locked": bool(row["locked"]),
        "finalized_id": int(row["finalized_id"]) if row["finalized_id"] else None,
        "sort_order": int(row["sort_order"] or 0),
        "updated_at": str(row["updated_at"]),
    }


def get_or_create(engine, account_id: int, project_id: int) -> dict:
    """按项目取计划；不存在时创建，并继承作品的总字数与分卷比例。"""
    from api.database import transaction
    from api.novel_tables import tables

    project = tables["novel_project"]
    with transaction(engine) as connection:
        existing = connection.execute(select(creation_plan).where(
            creation_plan.c.project_id == project_id,
            creation_plan.c.account_id == account_id)).mappings().first()
        if existing:
            return _plan_row(existing)
        source = connection.execute(select(
            project.c.target_word_count, project.c.volume_ratio).where(
            project.c.id == project_id)).mappings().first()
        if not source:
            raise LookupError("作品不存在")
        result = connection.execute(creation_plan.insert().values(
            account_id=account_id, project_id=project_id, stage="world_seed",
            total_word_count=int(source["target_word_count"] or 0),
            volume_ratio=source["volume_ratio"] or "",
            created_at=utcnow(), updated_at=utcnow()))
        plan_id = int(result.inserted_primary_key[0])
        row = connection.execute(select(creation_plan).where(
            creation_plan.c.id == plan_id)).mappings().one()
        return _plan_row(row)


def get_plan(engine, account_id: int, plan_id: int) -> dict | None:
    from api.database import transaction

    with transaction(engine) as connection:
        row = connection.execute(select(creation_plan).where(
            creation_plan.c.id == plan_id,
            creation_plan.c.account_id == account_id)).mappings().first()
    return _plan_row(row) if row else None


def save_world_seed(engine, account_id: int, plan_id: int, seed: dict) -> dict | None:
    from api.database import transaction

    with transaction(engine) as connection:
        result = connection.execute(update(creation_plan).where(
            creation_plan.c.id == plan_id,
            creation_plan.c.account_id == account_id).values(
            world_seed=json.dumps(seed, ensure_ascii=False),
            stage="world_seed",
            updated_at=utcnow()))
        if not result.rowcount:
            return None
        row = connection.execute(select(creation_plan).where(
            creation_plan.c.id == plan_id)).mappings().one()
    return _plan_row(row)


def update_stage(engine, account_id: int, plan_id: int, stage: str) -> dict | None:
    from api.database import transaction

    with transaction(engine) as connection:
        result = connection.execute(update(creation_plan).where(
            creation_plan.c.id == plan_id,
            creation_plan.c.account_id == account_id).values(stage=stage, updated_at=utcnow()))
        if not result.rowcount:
            return None
        row = connection.execute(select(creation_plan).where(
            creation_plan.c.id == plan_id)).mappings().one()
    return _plan_row(row)


def list_entities(engine, account_id: int, plan_id: int, kind: str | None = None) -> list[dict]:
    from api.database import transaction

    statement = select(creation_entity).where(
        creation_entity.c.plan_id == plan_id,
        creation_entity.c.account_id == account_id).order_by(
        creation_entity.c.sort_order, creation_entity.c.id)
    if kind:
        statement = statement.where(creation_entity.c.kind == kind)
    with transaction(engine) as connection:
        rows = connection.execute(statement).mappings().all()
    return [_entity_row(row) for row in rows]


def upsert_entity(engine, account_id: int, plan_id: int, kind: str, name: str, draft: dict,
                  sort_order: int = 0) -> dict:
    """创建或更新实体草稿；已定稿实体拒绝修改（返回后由 API 翻译成 409）。"""
    from api.database import transaction

    with transaction(engine) as connection:
        row = connection.execute(select(creation_entity).where(
            creation_entity.c.plan_id == plan_id,
            creation_entity.c.account_id == account_id,
            creation_entity.c.kind == kind,
            creation_entity.c.name == name)).mappings().first()
        if row and row["locked"]:
            raise PermissionError("实体已定稿，需先解锁再修改")
        if row:
            connection.execute(update(creation_entity).where(
                creation_entity.c.id == row["id"]).values(
                draft=json.dumps(draft, ensure_ascii=False),
                version=int(row["version"] or 1) + 1,
                sort_order=sort_order or int(row["sort_order"] or 0),
                updated_at=utcnow()))
            entity_id = int(row["id"])
        else:
            result = connection.execute(creation_entity.insert().values(
                account_id=account_id, plan_id=plan_id, kind=kind, name=name,
                draft=json.dumps(draft, ensure_ascii=False), version=1,
                locked=False, sort_order=sort_order, created_at=utcnow(), updated_at=utcnow()))
            entity_id = int(result.inserted_primary_key[0])
        saved = connection.execute(select(creation_entity).where(
            creation_entity.c.id == entity_id)).mappings().one()
    return _entity_row(saved)


def delete_entity(engine, account_id: int, entity_id: int) -> bool:
    from api.database import transaction

    with transaction(engine) as connection:
        result = connection.execute(creation_entity.delete().where(
            creation_entity.c.id == entity_id,
            creation_entity.c.account_id == account_id))
        return bool(result.rowcount)
