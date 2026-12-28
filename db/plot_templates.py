"""账号级剧情模板库：按作品与关键剧情分析发起、推进、伏笔揭示、剧情关联与结局。"""

import json
from datetime import datetime, timezone

from sqlalchemy import (BigInteger, Column, DateTime, ForeignKey, Integer, MetaData, String, Table, Text,
                        UniqueConstraint, delete, insert, select)
from sqlalchemy.dialects.mysql import BIGINT

from api.database import transaction


metadata = MetaData()
id_type = BigInteger().with_variant(BIGINT(unsigned=True), "mysql").with_variant(Integer, "sqlite")
account_type = id_type
Table("app_account", metadata, Column("id", account_type, primary_key=True))

plot_template = Table(
    "app_plot_template", metadata,
    Column("id", id_type, primary_key=True, autoincrement=True),
    Column("account_id", account_type, ForeignKey("app_account.id", ondelete="CASCADE"),
           nullable=False, index=True),
    Column("name", String(160), nullable=False),
    Column("source", String(200), nullable=False, default=""),
    Column("genre", String(40), nullable=False, default=""),
    Column("plot_scope", String(20), nullable=False, default=""),
    Column("plot_functions", Text, nullable=False, default="[]"),
    Column("applicable_stages", Text, nullable=False, default="[]"),
    Column("conflict_scale", String(20), nullable=False, default=""),
    Column("expected_words_min", Integer, nullable=False, default=0),
    Column("expected_words_max", Integer, nullable=False, default=0),
    Column("expected_words_basis", Text, nullable=False, default=""),
    Column("template_type", String(20), nullable=False, default="完整剧情"),
    Column("summary", Text, nullable=False, default=""),
    Column("initiation", Text, nullable=False, default=""),
    Column("progression", Text, nullable=False, default=""),
    Column("ending", Text, nullable=False, default=""),
    Column("foreshadowing", Text, nullable=False, default=""),
    Column("connections", Text, nullable=False, default=""),
    Column("conflict_construction", Text, nullable=False, default=""),
    Column("faction_analysis", Text, nullable=False, default="[]"),
    Column("cast_analysis", Text, nullable=False, default="{}"),
    Column("usage_advice", Text, nullable=False, default=""),
    Column("analysis", Text, nullable=False, default=""),
    Column("nodes", Text, nullable=False, default="[]"),
    Column("story_threads", Text, nullable=False, default="[]"),
    Column("arcs", Text, nullable=False, default="[]"),
    Column("promise", Text, nullable=False, default="{}"),
    Column("created_at", DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)),
    UniqueConstraint("account_id", "name", "source", name="uk_plot_template"),
)


def _load_nodes(value):
    try:
        data = json.loads(value or "[]")
    except (TypeError, ValueError):
        return []
    return data if isinstance(data, list) else []


def _load_structured(value, fallback):
    try:
        data = json.loads(value or "")
    except (TypeError, ValueError):
        return fallback
    return data if isinstance(data, type(fallback)) else fallback


def _row(row) -> dict:
    return {
        "id": row["id"], "account_id": row["account_id"], "name": row["name"],
        "source": row["source"], "genre": row["genre"],
        "plot_scope": row["plot_scope"],
        "plot_functions": _load_structured(row["plot_functions"], []),
        "applicable_stages": _load_structured(row["applicable_stages"], []),
        "conflict_scale": row["conflict_scale"],
        "expected_words_min": row["expected_words_min"],
        "expected_words_max": row["expected_words_max"],
        "expected_words_basis": row["expected_words_basis"],
        "template_type": row["template_type"], "summary": row["summary"],
        "initiation": row["initiation"], "progression": row["progression"],
        "ending": row["ending"], "analysis": row["analysis"], "nodes": _load_nodes(row["nodes"]),
        "story_threads": _load_structured(row["story_threads"], []),
        "arcs": _load_structured(row["arcs"], []),
        "promise": _load_structured(row["promise"], {}) or None,
        "foreshadowing": row["foreshadowing"], "connections": row["connections"],
        "conflict_construction": row["conflict_construction"],
        "faction_analysis": _load_structured(row["faction_analysis"], []),
        "cast_analysis": _load_structured(row["cast_analysis"], {}),
        "usage_advice": row["usage_advice"],
        "created_at": row["created_at"].isoformat() if row["created_at"] else "",
    }


def _normalize_key(*values) -> str:
    import re
    text = " ".join(str(value or "") for value in values).lower()
    return re.sub(r"[\s\W_]+", "", text)


def list_templates(engine, account_id: int, query: str = "", limit: int = 100) -> list[dict]:
    statement = select(plot_template).where(
        plot_template.c.account_id == account_id,
    )
    query = (query or "").strip()
    if query:
        like = f"%{query}%"
        statement = statement.where(plot_template.c.name.like(like) |
                                    plot_template.c.source.like(like) |
                                    plot_template.c.genre.like(like))
    statement = statement.order_by(plot_template.c.created_at.desc(),
                                   plot_template.c.id.desc()).limit(max(1, min(int(limit), 200)))
    with transaction(engine) as connection:
        rows = connection.execute(statement).mappings().all()
    return [_row(row) for row in rows]


def save_templates(engine, account_id: int, templates: list[dict]) -> tuple[list[dict], int, int]:
    created = 0
    updated = 0
    with transaction(engine) as connection:
        existing_rows = connection.execute(select(plot_template).where(
            plot_template.c.account_id == account_id)).mappings().all()
        by_key = {_normalize_key(row["name"], row["source"]): row["id"] for row in existing_rows}
        for item in templates:
            name = str(item.get("name") or "").strip()[:160]
            source = str(item.get("source") or "").strip()[:200]
            if not name:
                continue
            key = _normalize_key(name, source)
            values = {
                "genre": str(item.get("genre") or "").strip()[:40],
                "plot_scope": str(item.get("plot_scope") or "").strip()[:20],
                "plot_functions": json.dumps(item.get("plot_functions") or [], ensure_ascii=False),
                "applicable_stages": json.dumps(item.get("applicable_stages") or [], ensure_ascii=False),
                "conflict_scale": str(item.get("conflict_scale") or "").strip()[:20],
                "expected_words_min": max(0, int(item.get("expected_words_min") or 0)),
                "expected_words_max": max(0, int(item.get("expected_words_max") or 0)),
                "expected_words_basis": str(item.get("expected_words_basis") or "").strip(),
                "template_type": str(item.get("template_type") or "完整剧情").strip()[:20] or "完整剧情",
                "summary": str(item.get("summary") or "").strip(),
                "initiation": str(item.get("initiation") or "").strip(),
                "progression": str(item.get("progression") or "").strip(),
                "ending": str(item.get("ending") or "").strip(),
                "foreshadowing": str(item.get("foreshadowing") or "").strip(),
                "connections": str(item.get("connections") or "").strip(),
                "conflict_construction": str(item.get("conflict_construction") or "").strip(),
                "faction_analysis": json.dumps(item.get("faction_analysis") or [], ensure_ascii=False),
                "cast_analysis": json.dumps(item.get("cast_analysis") or {}, ensure_ascii=False),
                "usage_advice": str(item.get("usage_advice") or "").strip(),
                "analysis": str(item.get("analysis") or "").strip(),
                "nodes": json.dumps(item.get("nodes") or [], ensure_ascii=False),
                "story_threads": json.dumps(item.get("story_threads") or [], ensure_ascii=False),
                "arcs": json.dumps(item.get("arcs") or [], ensure_ascii=False),
                "promise": json.dumps(item.get("promise") or {}, ensure_ascii=False),
            }
            existing = by_key.get(key)
            if existing is None:
                existing = connection.execute(insert(plot_template).values(
                    account_id=account_id, name=name, source=source, **values)).inserted_primary_key[0]
                by_key[key] = existing
                created += 1
            else:
                connection.execute(plot_template.update().where(
                    plot_template.c.id == existing).values(**values))
                updated += 1
    rows = list_templates(engine, account_id, limit=200)
    return rows, created, updated


def delete_template(engine, account_id: int, template_id: int) -> bool:
    with transaction(engine) as connection:
        result = connection.execute(delete(plot_template).where(
            plot_template.c.id == template_id,
            plot_template.c.account_id == account_id))
    return bool(result.rowcount)
