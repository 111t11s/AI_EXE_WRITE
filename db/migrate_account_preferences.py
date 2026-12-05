"""为账号补充「创作偏好」字段（可重复执行）。"""

from sqlalchemy import inspect, text

from db.connection import get_engine

COLUMN = ("preferences",
          "JSON NULL COMMENT '创作偏好：题材/风格/基调/篇幅/不喜欢的元素/常用章数'")


def migrate(engine) -> bool:
    existing = {column["name"] for column in inspect(engine).get_columns("app_account")}
    name, definition = COLUMN
    if name in existing:
        return False
    with engine.begin() as connection:
        connection.execute(text(f"ALTER TABLE app_account ADD COLUMN {name} {definition} AFTER is_admin"))
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("创作偏好字段已添加" if migrate(engine) else "创作偏好字段已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
