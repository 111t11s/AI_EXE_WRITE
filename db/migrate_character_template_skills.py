"""Add app_character_template.skills for character skill archive."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    columns = {column["name"] for column in inspect(engine).get_columns("app_character_template")}
    if "skills" in columns:
        return False
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "ALTER TABLE app_character_template ADD COLUMN skills TEXT NOT NULL "
            "COMMENT '技能档案' AFTER charm")
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("角色模板技能档案列已添加" if migrate(engine) else "角色模板技能档案列已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
