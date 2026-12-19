"""新建小说五阶段流程的账号级草稿，保存后可在后续会话中续接。"""

from __future__ import annotations

import json

from sqlalchemy import (BigInteger, Column, DateTime, ForeignKey, Integer, MetaData, String, Table, Text,
                        delete, select, update)
from sqlalchemy.dialects.mysql import BIGINT, LONGTEXT

from api.database import transaction
from db.accounts import account_id_type, utcnow


metadata = MetaData()
id_type = BigInteger().with_variant(BIGINT(unsigned=True), "mysql").with_variant(Integer, "sqlite")
long_type = Text().with_variant(LONGTEXT(), "mysql")

Table("app_account", metadata, Column("id", account_id_type, primary_key=True))

novel_creation_draft = Table(
    "app_novel_creation_draft", metadata,
    Column("id", id_type, primary_key=True, autoincrement=True),
    Column("account_id", account_id_type, ForeignKey("app_account.id", ondelete="CASCADE"),
           nullable=False, index=True),
    Column("title", String(200), nullable=False, default=""),
    Column("stage", Integer, nullable=False, default=1),
    Column("payload", long_type, nullable=False),
    Column("created_at", DateTime, nullable=False, default=utcnow),
    Column("updated_at", DateTime, nullable=False, default=utcnow, onupdate=utcnow),
)


def _load(value) -> dict:
    if not value:
        return {}
    if isinstance(value, dict):
        return value
    try:
        loaded = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _time(value) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value or "")


def _summary(row) -> dict:
    payload = _load(row["payload"]) if "payload" in row.keys() else {}
    return {"id": int(row["id"]), "title": row["title"] or "", "stage": int(row["stage"] or 1),
            "flow_version": int(payload.get("flow_version") or 1),
            "created_at": _time(row["created_at"]), "updated_at": _time(row["updated_at"])}


def _detail(row) -> dict:
    return {**_summary(row), "payload": _load(row["payload"])}


def list_drafts(engine, account_id: int, limit: int = 100) -> list[dict]:
    statement = (select(novel_creation_draft.c.id, novel_creation_draft.c.title,
                        novel_creation_draft.c.stage, novel_creation_draft.c.payload,
                        novel_creation_draft.c.created_at,
                        novel_creation_draft.c.updated_at)
                 .where(novel_creation_draft.c.account_id == account_id)
                 .order_by(novel_creation_draft.c.updated_at.desc(), novel_creation_draft.c.id.desc())
                 .limit(max(1, min(int(limit), 200))))
    with transaction(engine) as connection:
        rows = connection.execute(statement).mappings().all()
    return [_summary(row) for row in rows]


def create_draft(engine, account_id: int, title: str, stage: int, payload: dict) -> dict:
    now = utcnow()
    with transaction(engine) as connection:
        result = connection.execute(novel_creation_draft.insert().values(
            account_id=account_id, title=str(title or "")[:200], stage=int(stage),
            payload=json.dumps(payload, ensure_ascii=False), created_at=now, updated_at=now))
        draft_id = int(result.inserted_primary_key[0])
        row = connection.execute(select(novel_creation_draft).where(
            novel_creation_draft.c.id == draft_id)).mappings().one()
    return _summary(row)


def get_draft(engine, account_id: int, draft_id: int) -> dict | None:
    with transaction(engine) as connection:
        row = connection.execute(select(novel_creation_draft).where(
            novel_creation_draft.c.id == draft_id,
            novel_creation_draft.c.account_id == account_id)).mappings().first()
    return _detail(row) if row else None


def update_draft(engine, account_id: int, draft_id: int, title: str, stage: int,
                 payload: dict) -> dict | None:
    now = utcnow()
    with transaction(engine) as connection:
        result = connection.execute(update(novel_creation_draft).where(
            novel_creation_draft.c.id == draft_id,
            novel_creation_draft.c.account_id == account_id).values(
            title=str(title or "")[:200], stage=int(stage),
            payload=json.dumps(payload, ensure_ascii=False), updated_at=now))
        if not result.rowcount:
            return None
        row = connection.execute(select(novel_creation_draft).where(
            novel_creation_draft.c.id == draft_id)).mappings().one()
    return _summary(row)


def delete_draft(engine, account_id: int, draft_id: int) -> bool:
    with transaction(engine) as connection:
        result = connection.execute(delete(novel_creation_draft).where(
            novel_creation_draft.c.id == draft_id,
            novel_creation_draft.c.account_id == account_id))
    return bool(result.rowcount)
