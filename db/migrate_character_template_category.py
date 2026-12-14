"""Add app_character_template.category for filtering template cards."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    columns = {column["name"] for column in inspect(engine).get_columns("app_character_template")}
    if "category" in columns:
        return False
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "ALTER TABLE app_character_template ADD COLUMN category VARCHAR(20) NOT NULL "
            "DEFAULT '其他' COMMENT '模板分类：主角/反派/女主/配角/角色魅力/其他' AFTER source")
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("角色模板分类列已添加" if migrate(engine) else "角色模板分类列已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
