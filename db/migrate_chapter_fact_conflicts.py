"""为章节补充「事实矛盾」字段（可重复执行）。"""

from sqlalchemy import inspect, text

from db.connection import get_engine

COLUMN = ("fact_conflicts",
          "JSON NULL COMMENT '本章与事实词典的矛盾（name/fact_value/conflict）'")


def migrate(engine) -> bool:
    existing = {column["name"] for column in inspect(engine).get_columns("novel_chapter")}
    name, definition = COLUMN
    if name in existing:
        return False
    with engine.begin() as connection:
        connection.execute(text(f"ALTER TABLE novel_chapter ADD COLUMN {name} {definition} AFTER actual_summary"))
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("事实矛盾字段已添加" if migrate(engine) else "事实矛盾字段已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
