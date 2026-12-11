"""Add app_character_template.analysis for visible character-analysis notes."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    columns = {column["name"] for column in inspect(engine).get_columns("app_character_template")}
    if "analysis" in columns:
        return False
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "ALTER TABLE app_character_template ADD COLUMN analysis TEXT NOT NULL "
            "COMMENT '人物分析思路' AFTER source_url")
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("角色模板分析列已添加" if migrate(engine) else "角色模板分析列已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
