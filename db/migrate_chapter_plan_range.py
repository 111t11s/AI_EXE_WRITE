"""为分卷补充「章节规划区间」字段（可重复执行）。

区间记录本卷规划覆盖的章号范围，用来判断缺号（包括末尾没规划成功的章节）。
"""

from sqlalchemy import inspect, text

from db.connection import get_engine

COLUMNS = {
    "planned_chapter_start": "INT UNSIGNED NULL COMMENT '本卷章节规划起始章号'",
    "planned_chapter_end": "INT UNSIGNED NULL COMMENT '本卷章节规划结束章号'",
}


def migrate(engine) -> bool:
    existing = {column["name"] for column in inspect(engine).get_columns("novel_outline_volume")}
    added = False
    with engine.begin() as connection:
        for name, definition in COLUMNS.items():
            if name not in existing:
                connection.execute(text(f"ALTER TABLE novel_outline_volume ADD COLUMN {name} {definition}"))
                added = True
    return added


def main() -> None:
    engine = get_engine()
    try:
        print("章节规划区间字段已添加" if migrate(engine) else "章节规划区间字段已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
