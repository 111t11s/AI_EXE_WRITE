"""杂记：关键事件、独特物品、灵兽、路人、功法等长期记录。"""

from datetime import timezone

from sqlalchemy import (BigInteger, Boolean, Column, DateTime, ForeignKey, Integer, String, Table, Text,
                        func, insert, select, update)
from sqlalchemy.dialects.mysql import BIGINT, LONGTEXT

from db.accounts import metadata, utcnow


id_type = BigInteger().with_variant(BIGINT(unsigned=True), "mysql").with_variant(Integer, "sqlite")
LONG_TYPE = Text().with_variant(LONGTEXT(), "mysql")
misc_note = Table(
    "novel_misc_note", metadata,
    Column("id", id_type, primary_key=True, autoincrement=True),
    Column("project_id", id_type, ForeignKey("novel_project.id", ondelete="CASCADE"),
           nullable=False, index=True),
    Column("note_type", String(32), nullable=False),
    Column("scope", String(16), nullable=False, default="global"),
    Column("volume_id", id_type, ForeignKey("novel_outline_volume.id", ondelete="SET NULL"), nullable=True),
    Column("title", String(200), nullable=False),
    Column("summary", Text, nullable=False, default=""),
    Column("details", LONG_TYPE, nullable=False, default=""),
    Column("source", String(16), nullable=False, default="analysis"),
    Column("first_chapter_id", id_type, ForeignKey("novel_chapter.id", ondelete="SET NULL"), nullable=True),
    Column("last_chapter_id", id_type, ForeignKey("novel_chapter.id", ondelete="SET NULL"), nullable=True),
    Column("merged_global_id", id_type, nullable=True),
    Column("merged_volume_id", id_type, ForeignKey("novel_outline_volume.id", ondelete="SET NULL"), nullable=True),
    Column("merged_at", DateTime, nullable=True),
    Column("manual_override", Boolean, nullable=False, default=False),
    Column("created_at", DateTime, nullable=False, default=utcnow),
    Column("updated_at", DateTime, nullable=False, default=utcnow, onupdate=utcnow),
)


def _iso(value):
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()


def _row(row) -> dict:
    return {
        "id": row["id"], "project_id": row["project_id"], "note_type": row["note_type"],
        "scope": row["scope"], "volume_id": row["volume_id"],
        "title": row["title"], "summary": row["summary"], "details": row["details"],
        "source": row["source"], "first_chapter_id": row["first_chapter_id"],
        "last_chapter_id": row["last_chapter_id"],
        "merged_global_id": row["merged_global_id"],
        "merged_volume_id": row["merged_volume_id"],
        "merged_at": _iso(row["merged_at"]),
        "manual_override": bool(row["manual_override"]),
        "created_at": _iso(row["created_at"]), "updated_at": _iso(row["updated_at"]),
    }


def list_page(engine, project_id: int, page: int = 1, page_size: int = 8, note_type: str = "all",
              scope: str = "all", volume_id: int | None = None):
    page = max(1, int(page))
    page_size = max(1, min(30, int(page_size)))
    clauses = [misc_note.c.project_id == project_id]
    if note_type != "all":
        clauses.append(misc_note.c.note_type == note_type)
    if scope != "all":
        clauses.append(misc_note.c.scope == scope)
    if volume_id is not None:
        clauses.append(misc_note.c.volume_id == volume_id)
    with engine.begin() as connection:
        total = connection.scalar(select(func.count()).select_from(misc_note).where(*clauses)) or 0
        counts = {row["note_type"]: row["count"] for row in connection.execute(
            select(misc_note.c.note_type, func.count().label("count")).where(
                misc_note.c.project_id == project_id).group_by(misc_note.c.note_type)).mappings()}
        scope_counts = {row["scope"]: row["count"] for row in connection.execute(
            select(misc_note.c.scope, func.count().label("count")).where(
                misc_note.c.project_id == project_id).group_by(misc_note.c.scope)).mappings()}
        rows = connection.execute(select(misc_note).where(*clauses).order_by(
            misc_note.c.updated_at.desc(), misc_note.c.id.desc()
        ).limit(page_size).offset((page - 1) * page_size)).mappings().all()
    return {"items": [_row(row) for row in rows], "total": total, "page": page,
            "page_size": page_size, "has_more": page * page_size < total,
            "type_counts": counts, "scope_counts": scope_counts}

def set_type(engine, project_id: int, note_id: int, note_type: str) -> bool:
    with engine.begin() as connection:
        result = connection.execute(update(misc_note).where(
            misc_note.c.id == note_id, misc_note.c.project_id == project_id).values(
            note_type=note_type[:32], updated_at=utcnow()))
        return result.rowcount > 0


def update_note(engine, project_id: int, note_id: int, values: dict) -> bool:
    updates = {}
    for key in ("scope", "volume_id", "note_type", "summary", "details",
                "manual_override", "merged_global_id", "merged_volume_id", "merged_at"):
        if key in values:
            updates[key] = values[key]
    if not updates:
        return False
    updates["updated_at"] = utcnow()
    with engine.begin() as connection:
        result = connection.execute(update(misc_note).where(
            misc_note.c.id == note_id, misc_note.c.project_id == project_id).values(**updates))
        return result.rowcount > 0


def get(engine, project_id: int, note_id: int):
    with engine.begin() as connection:
        row = connection.execute(select(misc_note).where(
            misc_note.c.id == note_id, misc_note.c.project_id == project_id)).mappings().first()
    return _row(row) if row else None


def create(engine, project_id: int, values: dict) -> int:
    with engine.begin() as connection:
        result = connection.execute(insert(misc_note).values(
            project_id=project_id,
            note_type=(values.get("note_type") or "event")[:32],
            scope=(values.get("scope") or "global")[:16],
            volume_id=values.get("volume_id"),
            title=values["title"][:200],
            summary=(values.get("summary") or "")[:4000],
            details=(values.get("details") or "")[:20000],
            source=values.get("source") or "manual",
            created_at=utcnow(), updated_at=utcnow()))
        return int(result.inserted_primary_key[0])


def titles(engine, project_id: int) -> list[dict]:
    with engine.begin() as connection:
        rows = connection.execute(select(
            misc_note.c.note_type, misc_note.c.title, misc_note.c.scope, misc_note.c.volume_id).where(
            misc_note.c.project_id == project_id)).mappings().all()
    return [dict(row) for row in rows]


def save_analysis_candidates(engine, project_id: int, chapter: dict, candidates: list[dict],
                             scope: str = "volume") -> int:
    saved = 0
    chapter_id = chapter.get("id")
    with engine.begin() as connection:
        rows = connection.execute(select(misc_note).where(
            misc_note.c.project_id == project_id)).mappings().all()
        volume_id = chapter.get("volume_id") if scope == "volume" else None
        existing = {(row["scope"], row["volume_id"], row["note_type"], row["title"].strip().casefold()): row
                    for row in rows}
        for item in candidates:
            name = (item.get("title") or "").strip()[:200]
            note_type = (item.get("note_type") or "event")[:32]
            if not name:
                continue
            key = (scope, volume_id, note_type, name.casefold())
            if key in existing:
                current = existing[key]
                values = {"last_chapter_id": chapter_id, "updated_at": utcnow()}
                if item.get("summary"):
                    values["summary"] = item["summary"][:4000]
                if item.get("details"):
                    values["details"] = item["details"][:20000]
                connection.execute(update(misc_note).where(misc_note.c.id == current["id"]).values(**values))
                continue
            connection.execute(insert(misc_note).values(
                project_id=project_id, note_type=note_type, scope=scope, volume_id=volume_id, title=name,
                summary=(item.get("summary") or "")[:4000],
                details=(item.get("details") or "")[:20000], source="analysis",
                first_chapter_id=chapter_id, last_chapter_id=chapter_id,
                created_at=utcnow(), updated_at=utcnow()))
            existing[key] = {"id": 0, "scope": scope, "volume_id": volume_id,
                             "note_type": note_type, "title": name}
            saved += 1
    return saved


def list_volume_notes(engine, project_id: int, volume_id: int) -> list[dict]:
    with engine.begin() as connection:
        rows = connection.execute(select(misc_note).where(
            misc_note.c.project_id == project_id,
            misc_note.c.scope == "volume",
            misc_note.c.volume_id == volume_id,
        ).order_by(misc_note.c.updated_at.desc(), misc_note.c.id.desc())).mappings().all()
    return [_row(row) for row in rows]


def list_global_notes(engine, project_id: int, limit: int = 200) -> list[dict]:
    with engine.begin() as connection:
        rows = connection.execute(select(misc_note).where(
            misc_note.c.project_id == project_id,
            misc_note.c.scope == "global",
        ).order_by(misc_note.c.updated_at.desc(), misc_note.c.id.desc()).limit(limit)).mappings().all()
    return [_row(row) for row in rows]


def volume_needs_merge(engine, project_id: int, volume_id: int) -> bool:
    with engine.begin() as connection:
        pending = connection.scalar(select(func.count()).select_from(misc_note).where(
            misc_note.c.project_id == project_id,
            misc_note.c.scope == "volume",
            misc_note.c.volume_id == volume_id,
            misc_note.c.merged_at.is_(None),
        ))
    return bool(pending)


def save_volume_merge(engine, project_id: int, volume_id: int, candidates: list[dict]) -> dict:
    """AI 卷末归并：写入/更新全局杂记，同时保留并标记本卷卷级记录。"""
    created = updated = skipped = 0
    now = utcnow()
    with engine.begin() as connection:
        globals_ = {(row["note_type"], row["title"].strip().casefold()): row for row in connection.execute(select(
            misc_note.c.id, misc_note.c.note_type, misc_note.c.title, misc_note.c.manual_override).where(
            misc_note.c.project_id == project_id, misc_note.c.scope == "global")).mappings().all()}
        for item in candidates:
            note_type = (item.get("note_type") or "event")[:32]
            title = (item.get("title") or "").strip()[:200]
            if not title:
                continue
            key = (note_type, title.casefold())
            current = globals_.get(key)
            if current and current["manual_override"]:
                skipped += 1
                continue
            values = {
                "note_type": note_type,
                "summary": (item.get("summary") or "")[:4000],
                "details": (item.get("details") or "")[:20000],
                "source": "volume_merge",
                "merged_volume_id": volume_id,
                "merged_at": now,
                "updated_at": now,
            }
            if current:
                connection.execute(update(misc_note).where(misc_note.c.id == current["id"]).values(**values))
                updated += 1
            else:
                result = connection.execute(insert(misc_note).values(
                    project_id=project_id, scope="global", volume_id=None, title=title,
                    manual_override=False, created_at=now, **values))
                globals_[key] = {"id": int(result.inserted_primary_key[0]), "note_type": note_type,
                                 "title": title, "manual_override": False}
                created += 1
        volume_rows = connection.execute(select(misc_note).where(
            misc_note.c.project_id == project_id,
            misc_note.c.scope == "volume",
            misc_note.c.volume_id == volume_id,
            misc_note.c.merged_at.is_(None),
        )).mappings().all()
        for row in volume_rows:
            target = globals_.get((row["note_type"], row["title"].strip().casefold()))
            connection.execute(update(misc_note).where(misc_note.c.id == row["id"]).values(
                merged_volume_id=volume_id, merged_global_id=target["id"] if target else None,
                merged_at=now, updated_at=now))
    return {"created": created, "updated": updated, "skipped": skipped,
            "marked": len(volume_rows)}
