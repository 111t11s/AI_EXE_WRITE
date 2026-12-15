"""Add app_character_template.factions and app_faction_template.members."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    added = False
    character_columns = {column["name"] for column in inspect(engine).get_columns("app_character_template")}
    if "factions" not in character_columns:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "ALTER TABLE app_character_template ADD COLUMN factions TEXT NOT NULL "
                "COMMENT '所属势力 JSON' AFTER tags")
        added = True
    faction_columns = {column["name"] for column in inspect(engine).get_columns("app_faction_template")}
    if "members" not in faction_columns:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "ALTER TABLE app_faction_template ADD COLUMN members TEXT NOT NULL "
                "COMMENT '成员角色名 JSON' AFTER summary")
        added = True
    return added


def main() -> None:
    engine = get_engine()
    try:
        print("角色模板势力列与势力模板成员列已添加" if migrate(engine) else "角色模板势力列与势力模板成员列已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
