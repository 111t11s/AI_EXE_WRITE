"""为章节补充正文检查状态字段（可重复执行）。"""

from sqlalchemy import inspect, text

from db.connection import get_engine

COLUMN = ("check_state",
          "JSON NULL COMMENT '正文生成后的检查状态（word_range/self_check/review/conformance）'")


def migrate(engine) -> bool:
    existing = {column["name"] for column in inspect(engine).get_columns("novel_chapter")}
    name, definition = COLUMN
    if name in existing:
        return False
    with engine.begin() as connection:
        connection.execute(text(f"ALTER TABLE novel_chapter ADD COLUMN {name} {definition} AFTER fact_conflicts"))
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("正文检查状态字段已添加" if migrate(engine) else "正文检查状态字段已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
