"""为小说项目补「导入来源」标记（TXT 导入的书籍显示「导入」标识），可重复执行。"""

from sqlalchemy import inspect, text

from db.connection import get_engine

COLUMN = "imported_from"
DEFINITION = "VARCHAR(260) NOT NULL DEFAULT '' COMMENT '从 txt 导入时的原文件名；空表示自建作品'"


def migrate(engine) -> bool:
    existing = {column["name"] for column in inspect(engine).get_columns("novel_project")}
    if COLUMN in existing:
        return False
    with engine.begin() as connection:
        connection.execute(text(f"ALTER TABLE novel_project ADD COLUMN {COLUMN} {DEFINITION} AFTER author"))
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("导入来源字段已添加" if migrate(engine) else "导入来源字段已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
