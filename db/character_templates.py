"""账号级网文角色模板库：联网检索到的经典人物原型，供角色生成参考。"""

import json
from datetime import datetime, timezone

from sqlalchemy import (BigInteger, Boolean, Column, DateTime, ForeignKey, Integer, MetaData, String, Table, Text,
                        UniqueConstraint, delete, insert, or_, select, update)
from sqlalchemy.dialects.mysql import BIGINT

from api.database import transaction
from core.template_rules import (LEGACY_CATEGORY_FUNCTIONS, LEGACY_CATEGORY_TO_POSITION,
                                 ROLE_FUNCTIONS, ROLE_POSITIONS)


metadata = MetaData()
id_type = BigInteger().with_variant(BIGINT(unsigned=True), "mysql").with_variant(Integer, "sqlite")
account_type = id_type
Table("app_account", metadata, Column("id", account_type, primary_key=True))

character_template = Table(
    "app_character_template", metadata,
    Column("id", id_type, primary_key=True, autoincrement=True),
    Column("account_id", account_type, ForeignKey("app_account.id", ondelete="CASCADE"),
           nullable=False, index=True),
    Column("name", String(160), nullable=False),
    Column("source", String(200), nullable=False, default=""),
    Column("genre", String(40), nullable=False, default=""),
    Column("category", String(20), nullable=False, default="其他"),
    Column("role_position", String(20), nullable=False, default="配角"),
    Column("role_functions", Text, nullable=False, default="[]"),
    Column("lead_candidate", Boolean, nullable=False, default=False),
    Column("archetype", String(80), nullable=False, default=""),
    Column("summary", Text, nullable=False, default=""),
    Column("traits", Text, nullable=False, default="[]"),
    Column("motivation", Text, nullable=False, default=""),
    Column("conflict", Text, nullable=False, default=""),
    Column("arc", Text, nullable=False, default=""),
    Column("appeal", Text, nullable=False, default=""),
    Column("charm", Text, nullable=False, default=""),
    Column("skills", Text, nullable=False, default=""),
    Column("tags", Text, nullable=False, default="[]"),
    Column("factions", Text, nullable=False, default="[]"),
    Column("source_url", Text, nullable=False, default=""),
    Column("analysis", Text, nullable=False, default=""),
    Column("injected_count", Integer, nullable=False, default=0),
    Column("is_shared", Boolean, nullable=False, default=False),
    Column("created_at", DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)),
    UniqueConstraint("account_id", "name", "source", name="uk_character_template"),
)


def _load_list(value):
    try:
        data = json.loads(value or "[]")
    except (TypeError, ValueError):
        return []
    return data if isinstance(data, list) else []


def _clean_names(value, limit=8, max_len=80) -> list[str]:
    result, seen = [], set()
    for raw in value if isinstance(value, list) else []:
        name = str(raw or "").strip()[:max_len]
        if name and name not in seen:
            seen.add(name)
            result.append(name)
        if len(result) >= limit:
            break
    return result


def _clean_factions(value) -> list[str]:
    # 「散人」是标签，不是势力名。
    return [name for name in _clean_names(value, limit=8) if name != "散人"]


def _tags_for_factions(tags, factions) -> list[str]:
    cleaned, seen = [], set()
    for raw in tags if isinstance(tags, list) else []:
        text = str(raw or "").strip()
        if text and text != "散人" and text not in seen:
            seen.add(text)
            cleaned.append(text)
        if len(cleaned) >= 8:
            break
    if not factions:
        cleaned = ["散人", *cleaned]
    return cleaned[:8]


def _category(category, archetype, name) -> str:
    value = str(category or "").strip()
    if value in {"主角", "反派", "女主", "配角", "其他"}:
        return value
    text = f"{archetype or ''} {name or ''}"
    if any(word in text for word in ("反派", "对手", "宿敌")):
        return "反派"
    if "女主" in text:
        return "女主"
    if any(word in text for word in ("主角", "男主")):
        return "主角"
    if any(word in text for word in ("配角", "盟友", "导师", "同伴")):
        return "配角"
    return "其他"


def _clean_functions(value) -> list[str]:
    cleaned, seen = [], set()
    for raw in value if isinstance(value, list) else []:
        text = str(raw or "").strip()
        if text in ROLE_FUNCTIONS and text not in seen:
            seen.add(text)
            cleaned.append(text)
        if len(cleaned) >= 8:
            break
    return cleaned


def _legacy_category(position: str, functions: list[str]) -> str:
    """保持旧 category 字段与旧客户端兼容，由新分类反向推导。"""
    if position == "主角":
        return "主角"
    if "反派·对手" in functions:
        return "反派"
    if position == "核心角色":
        return "女主" if ("女主" in functions or "红颜·道侣" in functions) else "配角"
    if position == "背景群像":
        return "其他"
    return "配角"


def _classification(item: dict, name: str) -> dict:
    """统一新旧分类字段；旧 category 仅在缺少新字段时作为映射依据。"""
    raw_category = str(item.get("category") or "").strip()
    legacy = raw_category in LEGACY_CATEGORY_TO_POSITION
    raw_position = str(item.get("role_position") or "").strip()
    guess = _category(raw_category if legacy else "", item.get("archetype"), name)
    if raw_position in ROLE_POSITIONS:
        position = raw_position
    elif legacy:
        position = LEGACY_CATEGORY_TO_POSITION[raw_category]
    else:
        position = LEGACY_CATEGORY_TO_POSITION.get(guess, "配角")
    functions = _clean_functions(item.get("role_functions"))
    if not functions and not raw_position:
        functions = list(LEGACY_CATEGORY_FUNCTIONS.get(raw_category if legacy else guess, ()))
    lead = bool(item.get("lead_candidate"))
    if not raw_position:
        lead = (raw_category if legacy else guess) == "主角"
    return {
        "category": _legacy_category(position, functions),
        "role_position": position,
        "role_functions": functions,
        "lead_candidate": lead,
    }


def _row(row) -> dict:
    return {
        "id": row["id"], "name": row["name"], "source": row["source"],
        "genre": row["genre"], "category": row["category"],
        "role_position": row["role_position"],
        "role_functions": _load_list(row["role_functions"]),
        "lead_candidate": bool(row["lead_candidate"]),
        "archetype": row["archetype"], "summary": row["summary"],
        "traits": _load_list(row["traits"]), "motivation": row["motivation"],
        "conflict": row["conflict"], "arc": row["arc"], "appeal": row["appeal"],
        "charm": row["charm"],
        "skills": row["skills"],
        "factions": _load_list(row["factions"]),
        "tags": _load_list(row["tags"]), "source_url": row["source_url"],
        "analysis": row["analysis"],
        "account_id": row["account_id"], "is_shared": bool(row["is_shared"]),
        "created_at": row["created_at"].isoformat() if row["created_at"] else "",
    }


def _normalize_key(*values) -> str:
    import re
    text = " ".join(str(value or "") for value in values).lower()
    return re.sub(r"[\s\W_]+", "", text)


def list_templates(engine, account_id: int, query: str = "", limit: int = 100,
                   genre: str = "") -> list[dict]:
    statement = select(character_template).where(or_(
        character_template.c.account_id == account_id,
        character_template.c.is_shared.is_(True)))
    query = (query or "").strip()
    if genre.strip():
        statement = statement.where(character_template.c.genre == genre.strip())
    if query:
        like = f"%{query}%"
        statement = statement.where(character_template.c.name.like(like) |
                                    character_template.c.source.like(like) |
                                    character_template.c.genre.like(like) |
                                    character_template.c.archetype.like(like))
    statement = statement.order_by(character_template.c.created_at.desc(),
                                   character_template.c.id.desc()).limit(max(1, min(int(limit), 200)))
    with transaction(engine) as connection:
        rows = connection.execute(statement).mappings().all()
    return [_row(row) for row in rows]


def get_template(engine, account_id: int, template_id: int) -> dict | None:
    with transaction(engine) as connection:
        row = connection.execute(select(character_template).where(
            character_template.c.id == template_id,
            character_template.c.account_id == account_id)).mappings().first()
    return _row(row) if row else None


def save_templates(engine, account_id: int, templates: list[dict]) -> tuple[list[dict], int, int]:
    created = 0
    updated = 0
    with transaction(engine) as connection:
        existing_rows = connection.execute(select(character_template).where(
            character_template.c.account_id == account_id)).mappings().all()
        by_key = {_normalize_key(row["name"], row["source"]): row["id"] for row in existing_rows}
        for item in templates:
            name = str(item.get("name") or "").strip()[:160]
            source = str(item.get("source") or "").strip()[:200]
            if not name:
                continue
            key = _normalize_key(name, source)
            factions = _clean_factions(item.get("factions"))
            classification = _classification(item, name)
            values = {
                "genre": str(item.get("genre") or "").strip()[:40],
                "category": classification["category"],
                "role_position": classification["role_position"],
                "role_functions": json.dumps(classification["role_functions"], ensure_ascii=False),
                "lead_candidate": classification["lead_candidate"],
                "archetype": str(item.get("archetype") or "").strip()[:80],
                "summary": str(item.get("summary") or "").strip(),
                "traits": json.dumps(item.get("traits") or [], ensure_ascii=False),
                "motivation": str(item.get("motivation") or "").strip(),
                "conflict": str(item.get("conflict") or "").strip(),
                "arc": str(item.get("arc") or "").strip(),
                "appeal": str(item.get("appeal") or "").strip(),
                "charm": str(item.get("charm") or "").strip(),
                "skills": str(item.get("skills") or "").strip(),
                "factions": json.dumps(factions, ensure_ascii=False),
                "tags": json.dumps(_tags_for_factions(item.get("tags"), factions), ensure_ascii=False),
                "source_url": str(item.get("source_url") or "").strip(),
                "analysis": str(item.get("analysis") or "").strip(),
            }
            existing = by_key.get(key)
            if existing is None:
                existing = connection.execute(insert(character_template).values(
                    account_id=account_id, name=name, source=source, **values)).inserted_primary_key[0]
                by_key[key] = existing
                created += 1
            else:
                connection.execute(character_template.update().where(
                    character_template.c.id == existing).values(**values))
                updated += 1
    rows = list_templates(engine, account_id, limit=200)
    return rows, created, updated


def update_template(engine, account_id: int, template_id: int, item: dict) -> dict | None:
    name = str(item.get("name") or "").strip()[:160]
    source = str(item.get("source") or "").strip()[:200]
    if not name:
        return None
    factions = _clean_factions(item.get("factions"))
    classification = _classification(item, name)
    values = {
        "name": name, "source": source,
        "category": classification["category"],
        "role_position": classification["role_position"],
        "role_functions": json.dumps(classification["role_functions"], ensure_ascii=False),
        "lead_candidate": classification["lead_candidate"],
        "archetype": str(item.get("archetype") or "").strip()[:80],
        "summary": str(item.get("summary") or "").strip(),
        "traits": json.dumps(item.get("traits") or [], ensure_ascii=False),
        "motivation": str(item.get("motivation") or "").strip(),
        "conflict": str(item.get("conflict") or "").strip(),
        "arc": str(item.get("arc") or "").strip(),
        "appeal": str(item.get("appeal") or "").strip(),
        "charm": str(item.get("charm") or "").strip(),
        "skills": str(item.get("skills") or "").strip(),
        "factions": json.dumps(factions, ensure_ascii=False),
        "tags": json.dumps(_tags_for_factions(item.get("tags"), factions), ensure_ascii=False),
        "source_url": str(item.get("source_url") or "").strip(),
        "analysis": str(item.get("analysis") or "").strip(),
    }
    with transaction(engine) as connection:
        result = connection.execute(update(character_template).where(
            character_template.c.id == template_id,
            character_template.c.account_id == account_id).values(**values))
        if not result.rowcount:
            return None
        row = connection.execute(select(character_template).where(
            character_template.c.id == template_id)).mappings().one()
    return _row(row)


def delete_template(engine, account_id: int, template_id: int) -> bool:
    with transaction(engine) as connection:
        result = connection.execute(delete(character_template).where(
            character_template.c.id == template_id,
            character_template.c.account_id == account_id))
    return bool(result.rowcount)


def mark_injected(engine, account_id: int, ids: list[int]) -> None:
    if not ids:
        return
    with transaction(engine) as connection:
        connection.execute(character_template.update().where(
            character_template.c.account_id == account_id,
            character_template.c.id.in_(ids)).values(
            injected_count=character_template.c.injected_count + 1))


def set_template_shared(engine, account_id: int, template_id: int, shared: bool) -> dict | None:
    with transaction(engine) as connection:
        result = connection.execute(update(character_template).where(
            character_template.c.id == template_id,
            character_template.c.account_id == account_id).values(is_shared=bool(shared)))
        if not result.rowcount:
            return None
        row = connection.execute(select(character_template).where(
            character_template.c.id == template_id)).mappings().one()
    return _row(row)


def set_template_classification(engine, account_id: int, template_id: int, role_position: str,
                                role_functions: list[str], lead_candidate: bool) -> dict | None:
    """只更新角色定位、功能标签与主角候选资格，不触碰人物正文。"""
    position = str(role_position or "").strip()
    if position not in ROLE_POSITIONS:
        return None
    functions = _clean_functions(role_functions)
    with transaction(engine) as connection:
        result = connection.execute(update(character_template).where(
            character_template.c.id == template_id,
            character_template.c.account_id == account_id).values(
            category=_legacy_category(position, functions),
            role_position=position,
            role_functions=json.dumps(functions, ensure_ascii=False),
            lead_candidate=bool(lead_candidate)))
        if not result.rowcount:
            return None
        row = connection.execute(select(character_template).where(
            character_template.c.id == template_id)).mappings().one()
    return _row(row)


def list_owned_templates(engine, account_id: int, limit: int = 2000) -> list[dict]:
    """只读取当前账号自己的角色模板（不含他人共享），用于势力关联同步。"""
    statement = select(character_template).where(
        character_template.c.account_id == account_id
    ).order_by(character_template.c.created_at.desc(), character_template.c.id.desc()).limit(max(1, min(int(limit), 2000)))
    with transaction(engine) as connection:
        rows = connection.execute(statement).mappings().all()
    return [_row(row) for row in rows]


def set_template_factions(engine, account_id: int, template_id: int, factions) -> bool:
    """同步角色势力栏，并按有无势力维护「散人」标签。"""
    cleaned = _clean_factions(factions)
    with transaction(engine) as connection:
        row = connection.execute(select(character_template.c.tags).where(
            character_template.c.id == template_id,
            character_template.c.account_id == account_id)).mappings().first()
        if not row:
            return False
        tags = _tags_for_factions(_load_list(row["tags"]), cleaned)
        connection.execute(update(character_template).where(
            character_template.c.id == template_id,
            character_template.c.account_id == account_id).values(
            factions=json.dumps(cleaned, ensure_ascii=False),
            tags=json.dumps(tags, ensure_ascii=False)))
    return True
