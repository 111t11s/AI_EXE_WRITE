"""Add app_creation_plan.template_refs for selected character/plot templates."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    columns = {column["name"] for column in inspect(engine).get_columns("app_creation_plan")}
    if "template_refs" in columns:
        return False
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "ALTER TABLE app_creation_plan ADD COLUMN template_refs LONGTEXT NULL "
            "COMMENT '选中的角色/剧情模板 ID JSON' AFTER seed_draft")
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("创作模板引用列已添加" if migrate(engine) else "创作模板引用列已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
