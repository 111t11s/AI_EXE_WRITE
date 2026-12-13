"""Add app_character_template.genre for source-work type filtering."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    columns = {column["name"] for column in inspect(engine).get_columns("app_character_template")}
    if "genre" in columns:
        return False
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "ALTER TABLE app_character_template ADD COLUMN genre VARCHAR(40) NOT NULL "
            "DEFAULT '' COMMENT '出处作品类型' AFTER source")
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("角色模板出处类型列已添加" if migrate(engine) else "角色模板出处类型列已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
