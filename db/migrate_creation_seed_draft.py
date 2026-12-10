"""Add app_creation_plan.seed_draft for resumable world-seed wizard."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    columns = {column["name"] for column in inspect(engine).get_columns("app_creation_plan")}
    if "seed_draft" in columns:
        return False
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "ALTER TABLE app_creation_plan ADD COLUMN seed_draft LONGTEXT NULL "
            "COMMENT '世界观种子逐题草稿 JSON' AFTER allocation")
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("世界观种子草稿列已添加" if migrate(engine) else "世界观种子草稿列已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
