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
    Column("allocation", long_type, nullable=True),
    Column("seed_draft", long_type, nullable=True),
    Column("stage_constructs", long_type, nullable=True),
    Column("template_refs", long_type, nullable=True),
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
    Column("finalized_version", Integer, nullable=False, default=0),
    Column("sort_order", Integer, nullable=False, default=0),
    Column("created_at", DateTime, nullable=False, default=utcnow),
    Column("updated_at", DateTime, nullable=False, default=utcnow, onupdate=utcnow),
)


creation_entity_version = Table(
    "app_creation_entity_version", metadata,
    Column("id", id_type, primary_key=True, autoincrement=True),
    Column("account_id", account_id_type, ForeignKey("app_account.id", ondelete="CASCADE"), nullable=False),
    Column("entity_id", id_type, ForeignKey("app_creation_entity.id", ondelete="CASCADE"), nullable=False),
    Column("version", Integer, nullable=False),
    Column("draft", long_type, nullable=False),
    Column("source", String(20), nullable=False, default="manual"),
    Column("created_at", DateTime, nullable=False, default=utcnow),
)

creation_message = Table(
    "app_creation_message", metadata,
    Column("id", id_type, primary_key=True, autoincrement=True),
    Column("account_id", account_id_type, ForeignKey("app_account.id", ondelete="CASCADE"), nullable=False),
    Column("plan_id", id_type, ForeignKey("app_creation_plan.id", ondelete="CASCADE"), nullable=False),
    Column("entity_id", id_type, ForeignKey("app_creation_entity.id", ondelete="CASCADE"), nullable=False),
    Column("role", String(20), nullable=False),
    Column("content", long_type, nullable=False),
    Column("created_at", DateTime, nullable=False, default=utcnow),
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
        "allocation": _load(row["allocation"]),
        "seed_draft": _load(row["seed_draft"]),
        "stage_constructs": _load(row["stage_constructs"]),
        "template_refs": _load(row["template_refs"]),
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
        "finalized_version": int(row["finalized_version"] or 0),
        "sort_order": int(row["sort_order"] or 0),
        "updated_at": str(row["updated_at"]),
    }


def _insert_version(connection, account_id: int, entity_id: int, version: int,
                    draft: dict, source: str = "manual") -> None:
    connection.execute(creation_entity_version.insert().values(
        account_id=account_id, entity_id=entity_id, version=version,
        draft=json.dumps(draft, ensure_ascii=False), source=source, created_at=utcnow()))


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


def save_allocation(engine, account_id: int, plan_id: int, allocation: dict,
                    total_word_count: int = 0, volume_ratio: str = "",
                    stage: str = "allocate") -> dict | None:
    from api.database import transaction

    with transaction(engine) as connection:
        values = {"allocation": json.dumps(allocation, ensure_ascii=False),
                  "stage": stage, "updated_at": utcnow()}
        if total_word_count:
            values["total_word_count"] = int(total_word_count)
        if volume_ratio:
            values["volume_ratio"] = volume_ratio
        result = connection.execute(update(creation_plan).where(
            creation_plan.c.id == plan_id,
            creation_plan.c.account_id == account_id).values(**values))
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
            version = int(row["version"] or 1) + 1
            connection.execute(update(creation_entity).where(
                creation_entity.c.id == row["id"]).values(
                draft=json.dumps(draft, ensure_ascii=False), version=version,
                sort_order=sort_order or int(row["sort_order"] or 0),
                updated_at=utcnow()))
            entity_id = int(row["id"])
            _insert_version(connection, account_id, entity_id, version, draft, "manual")
        else:
            result = connection.execute(creation_entity.insert().values(
                account_id=account_id, plan_id=plan_id, kind=kind, name=name,
                draft=json.dumps(draft, ensure_ascii=False), version=1,
                locked=False, sort_order=sort_order, created_at=utcnow(), updated_at=utcnow()))
            entity_id = int(result.inserted_primary_key[0])
            _insert_version(connection, account_id, entity_id, 1, draft, "generated")
        saved = connection.execute(select(creation_entity).where(
            creation_entity.c.id == entity_id)).mappings().one()
    return _entity_row(saved)


def mark_finalized(engine, account_id: int, entity_id: int, finalized_id: int,
                   version: int) -> None:
    from api.database import transaction

    with transaction(engine) as connection:
        connection.execute(update(creation_entity).where(
            creation_entity.c.id == entity_id,
            creation_entity.c.account_id == account_id).values(
            finalized_id=int(finalized_id), finalized_version=int(version),
            updated_at=utcnow()))


def get_entity(engine, account_id: int, entity_id: int) -> dict | None:
    from api.database import transaction

    with transaction(engine) as connection:
        row = connection.execute(select(creation_entity).where(
            creation_entity.c.id == entity_id,
            creation_entity.c.account_id == account_id)).mappings().first()
    return _entity_row(row) if row else None


def save_entity_draft(engine, account_id: int, entity_id: int, draft: dict,
                      source: str = "manual") -> dict | None:
    """手动保存一个实体草稿；已定稿实体拒绝修改。"""
    from api.database import transaction

    with transaction(engine) as connection:
        row = connection.execute(select(creation_entity).where(
            creation_entity.c.id == entity_id,
            creation_entity.c.account_id == account_id)).mappings().first()
        if not row:
            return None
        if row["locked"]:
            raise PermissionError("实体已定稿，需先解锁再修改")
        version = int(row["version"] or 1) + 1
        connection.execute(update(creation_entity).where(
            creation_entity.c.id == entity_id).values(
            draft=json.dumps(draft, ensure_ascii=False), version=version,
            updated_at=utcnow()))
        _insert_version(connection, account_id, entity_id, version, draft, source)
        saved = connection.execute(select(creation_entity).where(
            creation_entity.c.id == entity_id)).mappings().one()
    return _entity_row(saved)


def replace_entities(engine, account_id: int, plan_id: int, kind: str, drafts: list[dict]) -> list[dict]:
    """用一批生成结果替换未定稿实体；同名已定稿实体保留，不覆盖。"""
    from api.database import transaction

    with transaction(engine) as connection:
        existing = connection.execute(select(creation_entity).where(
            creation_entity.c.plan_id == plan_id,
            creation_entity.c.account_id == account_id,
            creation_entity.c.kind == kind)).mappings().all()
        locked = {row["name"]: row for row in existing if row["locked"]}
        keep_names = set()
        for index, draft in enumerate(drafts, 1):
            name = str(draft.get("name") or "").strip()
            if not name:
                continue
            keep_names.add(name)
            if name in locked:
                continue
            current = next((row for row in existing if row["name"] == name and not row["locked"]), None)
            if current:
                version = int(current["version"] or 1) + 1
                connection.execute(update(creation_entity).where(
                    creation_entity.c.id == current["id"]).values(
                    draft=json.dumps(draft, ensure_ascii=False), version=version,
                    sort_order=index, updated_at=utcnow()))
                _insert_version(connection, account_id, current["id"], version, draft, "generated")
            else:
                result = connection.execute(creation_entity.insert().values(
                    account_id=account_id, plan_id=plan_id, kind=kind, name=name,
                    draft=json.dumps(draft, ensure_ascii=False), version=1,
                    locked=False, sort_order=index, created_at=utcnow(), updated_at=utcnow()))
                _insert_version(connection, account_id, int(result.inserted_primary_key[0]), 1,
                                draft, "generated")
        # 删除本次生成中已经消失、且未定稿的旧实体；锁定实体始终保留。
        for row in existing:
            if not row["locked"] and row["name"] not in keep_names:
                connection.execute(creation_entity.delete().where(
                    creation_entity.c.id == row["id"]))
        rows = connection.execute(select(creation_entity).where(
            creation_entity.c.plan_id == plan_id,
            creation_entity.c.account_id == account_id,
            creation_entity.c.kind == kind).order_by(
            creation_entity.c.sort_order, creation_entity.c.id)).mappings().all()
    return [_entity_row(row) for row in rows]


def delete_entity(engine, account_id: int, entity_id: int) -> bool:
    from api.database import transaction

    with transaction(engine) as connection:
        result = connection.execute(creation_entity.delete().where(
            creation_entity.c.id == entity_id,
            creation_entity.c.account_id == account_id))
        return bool(result.rowcount)


def _version_row(row) -> dict:
    return {
        "version": int(row["version"]),
        "draft": _load(row["draft"]) or {},
        "source": row["source"],
        "created_at": str(row["created_at"]),
    }


def list_versions(engine, account_id: int, entity_id: int) -> list[dict]:
    from api.database import transaction

    with transaction(engine) as connection:
        rows = connection.execute(select(creation_entity_version).where(
            creation_entity_version.c.entity_id == entity_id,
            creation_entity_version.c.account_id == account_id).order_by(
            creation_entity_version.c.version.desc())).mappings().all()
    return [_version_row(row) for row in rows]


def save_seed_draft(engine, account_id: int, plan_id: int, draft: dict) -> dict | None:
    from api.database import transaction

    with transaction(engine) as connection:
        result = connection.execute(update(creation_plan).where(
            creation_plan.c.id == plan_id,
            creation_plan.c.account_id == account_id).values(
            seed_draft=json.dumps(draft, ensure_ascii=False), updated_at=utcnow()))
        if not result.rowcount:
            return None
        row = connection.execute(select(creation_plan).where(
            creation_plan.c.id == plan_id)).mappings().one()
    return _plan_row(row)


def save_template_refs(engine, account_id: int, plan_id: int, refs: dict) -> dict | None:
    from api.database import transaction

    with transaction(engine) as connection:
        result = connection.execute(update(creation_plan).where(
            creation_plan.c.id == plan_id,
            creation_plan.c.account_id == account_id).values(
            template_refs=json.dumps(refs, ensure_ascii=False), updated_at=utcnow()))
        if not result.rowcount:
            return None
        row = connection.execute(select(creation_plan).where(
            creation_plan.c.id == plan_id)).mappings().one()
    return _plan_row(row)


def restore_version(engine, account_id: int, entity_id: int, version: int) -> dict | None:
    from api.database import transaction

    with transaction(engine) as connection:
        entity = connection.execute(select(creation_entity).where(
            creation_entity.c.id == entity_id,
            creation_entity.c.account_id == account_id)).mappings().first()
        if not entity:
            return None
        if entity["locked"]:
            raise PermissionError("实体已定稿，需先解锁再回退")
        snapshot = connection.execute(select(creation_entity_version).where(
            creation_entity_version.c.entity_id == entity_id,
            creation_entity_version.c.account_id == account_id,
            creation_entity_version.c.version == int(version))).mappings().first()
        if not snapshot:
            raise LookupError("版本不存在")
        draft = _load(snapshot["draft"]) or {}
        new_version = int(entity["version"] or 1) + 1
        connection.execute(update(creation_entity).where(
            creation_entity.c.id == entity_id).values(
            draft=json.dumps(draft, ensure_ascii=False), version=new_version,
            updated_at=utcnow()))
        _insert_version(connection, account_id, entity_id, new_version, draft, "restore")
        saved = connection.execute(select(creation_entity).where(
            creation_entity.c.id == entity_id)).mappings().one()
    return _entity_row(saved)


def set_locked(engine, account_id: int, entity_id: int, locked: bool) -> dict | None:
    from api.database import transaction

    with transaction(engine) as connection:
        result = connection.execute(update(creation_entity).where(
            creation_entity.c.id == entity_id,
            creation_entity.c.account_id == account_id).values(
            locked=bool(locked), updated_at=utcnow()))
        if not result.rowcount:
            return None
        saved = connection.execute(select(creation_entity).where(
            creation_entity.c.id == entity_id)).mappings().one()
    return _entity_row(saved)


def _message_row(row) -> dict:
    return {
        "id": int(row["id"]),
        "entity_id": int(row["entity_id"]),
        "role": row["role"],
        "content": row["content"],
        "created_at": str(row["created_at"]),
    }


def list_messages(engine, account_id: int, entity_id: int, limit: int = 100) -> list[dict]:
    from api.database import transaction

    with transaction(engine) as connection:
        rows = connection.execute(select(creation_message).where(
            creation_message.c.entity_id == entity_id,
            creation_message.c.account_id == account_id).order_by(
            creation_message.c.id).limit(limit)).mappings().all()
    return [_message_row(row) for row in rows]


def add_message(engine, account_id: int, plan_id: int, entity_id: int, role: str,
                content: str) -> dict:
    from api.database import transaction

    with transaction(engine) as connection:
        result = connection.execute(creation_message.insert().values(
            account_id=account_id, plan_id=plan_id, entity_id=entity_id, role=role,
            content=content, created_at=utcnow()))
        row = connection.execute(select(creation_message).where(
            creation_message.c.id == int(result.inserted_primary_key[0]))).mappings().one()
    return _message_row(row)
