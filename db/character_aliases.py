"""角色别名/称谓：正文里出现的简称、职称、绰号都映射到同一个角色。"""

from sqlalchemy import (BigInteger, Column, DateTime, Integer, String, Table, delete, insert, select)
from sqlalchemy.dialects.mysql import BIGINT

from db.accounts import metadata, utcnow


id_type = BigInteger().with_variant(BIGINT(unsigned=True), "mysql").with_variant(Integer, "sqlite")

character_alias = Table(
    "app_character_alias", metadata,
    Column("id", id_type, primary_key=True, autoincrement=True),
    Column("project_id", id_type, nullable=False, index=True),
    Column("character_id", id_type, nullable=False, index=True),
    Column("alias", String(160), nullable=False),
    Column("created_at", DateTime, nullable=False, default=utcnow),
)


def save_aliases(engine, project_id: int, character_id: int, aliases) -> int:
    """写入别名；与已有别名或同角色重名时跳过，返回新增条数。"""
    names = []
    for item in aliases or []:
        label = str(item or "").strip()[:160]
        if label and label not in names:
            names.append(label)
    if not names:
        return 0
    saved = 0
    with engine.begin() as connection:
        existing = set(connection.scalars(select(character_alias.c.alias).where(
            character_alias.c.project_id == project_id)))
        for label in names:
            if label in existing:
                continue
            connection.execute(insert(character_alias).values(
                project_id=project_id, character_id=character_id, alias=label))
            existing.add(label)
            saved += 1
    return saved


def aliases_by_character(engine, project_id: int) -> dict[int, list[str]]:
    with engine.connect() as connection:
        rows = connection.execute(select(character_alias.c.character_id, character_alias.c.alias)
                                  .where(character_alias.c.project_id == project_id)).all()
    result: dict[int, list[str]] = {}
    for character_id, alias in rows:
        result.setdefault(int(character_id), []).append(alias)
    return result


def resolve_names(engine, project_id: int) -> dict[str, int]:
    """别名与角色名都映射到 character_id，用于正文实体去重。"""
    from api.novel_tables import tables
    character = tables["novel_character"]
    with engine.connect() as connection:
        rows = connection.execute(select(character.c.id, character.c.name).where(
            character.c.project_id == project_id)).all()
        aliases = connection.execute(select(character_alias.c.character_id, character_alias.c.alias)
                                     .where(character_alias.c.project_id == project_id)).all()
    mapping = {str(name).strip(): int(character_id) for character_id, name in rows}
    for character_id, alias in aliases:
        mapping.setdefault(str(alias).strip(), int(character_id))
    return {name: value for name, value in mapping.items() if name}


def delete_for_character(engine, character_id: int) -> None:
    with engine.begin() as connection:
        connection.execute(delete(character_alias).where(character_alias.c.character_id == character_id))
