"""为账号补充「主模型」字段（可重复执行）。

主模型存模型配置 ID（/api/v1/models 返回的 items[].id）；NULL 表示跟随系统默认模型。
"""

from sqlalchemy import inspect, text

from db.connection import get_engine

COLUMN = ("default_model",
          "VARCHAR(40) NULL COMMENT '账号主模型配置 ID，NULL 表示跟随系统默认'")


def migrate(engine) -> bool:
    inspector = inspect(engine)
    if not inspector.has_table("app_account"):
        raise ValueError("请先运行 python -m db.migrate_accounts 初始化账号表")
    existing = {column["name"] for column in inspector.get_columns("app_account")}
    name, definition = COLUMN
    if name in existing:
        return False
    with engine.begin() as connection:
        connection.execute(text(f"ALTER TABLE app_account ADD COLUMN {name} {definition} AFTER is_admin"))
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("账号主模型字段已添加" if migrate(engine) else "账号主模型字段已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
