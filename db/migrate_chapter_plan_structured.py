"""为章节补充结构化规划 JSON 字段（可重复执行）。"""

from sqlalchemy import inspect, text

from db.connection import get_engine


def migrate(engine) -> bool:
    existing = {column["name"] for column in inspect(engine).get_columns("novel_chapter")}
    if "plan" in existing:
        return False
    with engine.begin() as connection:
        connection.execute(text(
            "ALTER TABLE novel_chapter ADD COLUMN plan JSON NULL "
            "COMMENT '章节结构化规划：theme/contract/cast/scenes' AFTER summary"))
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("章节结构化规划字段已添加" if migrate(engine) else "章节结构化规划字段已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
