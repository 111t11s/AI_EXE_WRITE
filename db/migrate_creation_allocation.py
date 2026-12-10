"""Add app_creation_plan.allocation for the volume plot allocation."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    inspector = inspect(engine)
    columns = {column["name"] for column in inspector.get_columns("app_creation_plan")}
    if "allocation" in columns:
        return False
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "ALTER TABLE app_creation_plan ADD COLUMN allocation LONGTEXT NULL "
            "COMMENT '剧情分配方案 JSON' AFTER world_seed")
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("剧情分配列已添加" if migrate(engine) else "剧情分配列已存在，无需迁移")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
