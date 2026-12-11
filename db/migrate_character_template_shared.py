"""Add app_character_template.is_shared for account-wide shared templates."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    columns = {column["name"] for column in inspect(engine).get_columns("app_character_template")}
    if "is_shared" in columns:
        return False
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "ALTER TABLE app_character_template ADD COLUMN is_shared TINYINT(1) NOT NULL "
            "DEFAULT 0 COMMENT '是否共享给全账号' AFTER injected_count")
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("角色模板共享列已添加" if migrate(engine) else "角色模板共享列已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
