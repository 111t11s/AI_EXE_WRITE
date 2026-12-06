"""Resolve every novel resource to its owning account in SQL."""

from fastapi import HTTPException
from sqlalchemy import and_, select, true

from api.database import transaction
from api.novel_tables import tables


# Additional foreign keys are checked too, so a payload cannot link another
# account's faction, chapter volume, character or questionnaire project.
LINKS = {
    "novel_design_session": {"project_id": "novel_project"},
    "novel_design_message": {"session_id": "novel_design_session"},
    "novel_world": {"project_id": "novel_project"},
    "novel_region": {"world_id": "novel_world"},
    "novel_power_system": {"world_id": "novel_world"},
    "novel_power_rank": {"power_system_id": "novel_power_system"},
    "novel_cheat_system": {"world_id": "novel_world"},
    "novel_faction": {"world_id": "novel_world"},
    "novel_character": {"project_id": "novel_project", "faction_id": "novel_faction"},
    "novel_character_relationship": {"source_character_id": "novel_character", "target_character_id": "novel_character"},
    "novel_outline": {"project_id": "novel_project"},
    "novel_outline_volume": {"outline_id": "novel_outline"},
    "novel_plot_beat": {"volume_id": "novel_outline_volume"},
    "novel_volume_character": {"volume_id": "novel_outline_volume", "character_id": "novel_character"},
    "novel_chapter": {"project_id": "novel_project", "volume_id": "novel_outline_volume"},
    "novel_fact": {"project_id": "novel_project"},
    "app_character_alias": {"project_id": "novel_project", "character_id": "novel_character"},
}


def project_id_of(connection, table_name: str, record_id):
    """沿 LINKS 逐级上溯到 novel_project，返回项目 ID（找不到返回 None）。"""
    current, value = table_name, record_id
    for _ in range(6):
        if current == "novel_project":
            try:
                return int(value)
            except (TypeError, ValueError):
                return None
        link = LINKS.get(current)
        if not link:
            return None
        column, parent = next(iter(link.items()))
        table = tables[current]
        value = connection.execute(select(table.c[column]).where(table.c.id == value)).scalar()
        if value is None:
            return None
        current = parent
    return None


def project_id_for_values(connection, table_name: str, values: dict):
    """新建记录时按外键推断所属项目。"""
    if table_name == "novel_project":
        return values.get("id")
    for column, parent in (LINKS.get(table_name) or {}).items():
        value = values.get(column)
        if value is not None:
            return project_id_of(connection, parent, value)
    return None

def owned_condition(relation, account_id):
    if "account_id" in relation.c:
        condition = relation.c.account_id == account_id
        if relation.name == "novel_project" and "deleted_at" in relation.c:
            condition = and_(condition, relation.c.deleted_at.is_(None))
        return condition
    foreign_key, parent_name = next(iter(LINKS[relation.name].items()))
    parent = tables[parent_name]
    return relation.c[foreign_key].in_(select(parent.c.id).where(owned_condition(parent, account_id)))


def require_owned(connection, table_name, record_id, account_id):
    relation = tables[table_name]
    exists = connection.scalar(select(relation.c.id).where(relation.c.id == record_id,
                                                          owned_condition(relation, account_id)))
    if exists is None:
        raise HTTPException(404, "记录不存在")


def validate_owned_links(connection, relation, values, account_id):
    for foreign_key, parent in LINKS.get(relation.name, {}).items():
        if values.get(foreign_key) is not None:
            require_owned(connection, parent, values[foreign_key], account_id)


def readable_condition(relation, user):
    # Private questionnaire conversations remain scoped to their creator.
    if user.is_admin and relation.name not in {"novel_design_session", "novel_design_message"}:
        return true()
    return owned_condition(relation, user.id)


def require_readable(connection, table_name, record_id, user):
    relation = tables[table_name]
    exists = connection.scalar(select(relation.c.id).where(
        relation.c.id == record_id, readable_condition(relation, user)))
    if exists is None:
        raise HTTPException(404, "记录不存在")


def require_resource(engine, table_name, record_id, account_id):
    with transaction(engine) as connection:
        require_owned(connection, table_name, record_id, account_id)
