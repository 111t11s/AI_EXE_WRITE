"""Add app_creation_plan.stage_constructs for new-novel stage constructs."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    inspector = inspect(engine)
    if not inspector.has_table("app_creation_plan"):
        raise ValueError("请先导入 db/schema.sql 初始化小说表")
    columns = {column["name"] for column in inspector.get_columns("app_creation_plan")}
    if "stage_constructs" in columns:
        return False
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "ALTER TABLE app_creation_plan ADD COLUMN stage_constructs LONGTEXT NULL "
            "COMMENT '新建小说五阶段构造与设置 JSON' AFTER seed_draft")
    return True


def main() -> None:
    engine = get_engine()
    try:
        added = migrate(engine)
        print("新建小说阶段构造列已添加" if added else "新建小说阶段构造列已存在，无需迁移")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
