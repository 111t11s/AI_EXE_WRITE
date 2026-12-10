"""Add app_creation_entity.finalized_version for formal-profile sync tracking."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    columns = {column["name"] for column in inspect(engine).get_columns("app_creation_entity")}
    if "finalized_version" in columns:
        return False
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "ALTER TABLE app_creation_entity ADD COLUMN finalized_version INT UNSIGNED NOT NULL "
            "DEFAULT 0 COMMENT '已同步到正式档案的草稿版本' AFTER finalized_id")
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("正式档案同步版本列已添加" if migrate(engine) else "正式档案同步版本列已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
