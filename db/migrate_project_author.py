"""为小说项目补充作者署名（TXT 导入需要），可重复执行。"""

from sqlalchemy import inspect, text

from db.connection import get_engine

COLUMN = "author"
DEFINITION = "VARCHAR(120) NOT NULL DEFAULT '' COMMENT '作者署名（导入 txt 时从文件读取）'"


def migrate(engine) -> bool:
    existing = {column["name"] for column in inspect(engine).get_columns("novel_project")}
    if COLUMN in existing:
        return False
    with engine.begin() as connection:
        connection.execute(text(f"ALTER TABLE novel_project ADD COLUMN {COLUMN} {DEFINITION} AFTER title"))
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("作者字段已添加" if migrate(engine) else "作者字段已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
