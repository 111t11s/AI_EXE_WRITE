"""为章节补充「章首引子 / 章末钩子」形态字段（可重复执行）。"""

from sqlalchemy import inspect, text

from db.connection import get_engine

COLUMNS = {
    "opening_type": "VARCHAR(32) NOT NULL DEFAULT '' COMMENT '章首引子类型（规划填）'",
    "hook_type": "VARCHAR(32) NOT NULL DEFAULT '' COMMENT '章末钩子类型（规划填）'",
    "hook_strength": "INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '钩子强度 1-5，0 表示未标注'",
}


def migrate(engine) -> bool:
    existing = {column["name"] for column in inspect(engine).get_columns("novel_chapter")}
    added = False
    with engine.begin() as connection:
        for name, definition in COLUMNS.items():
            if name not in existing:
                connection.execute(text(
                    f"ALTER TABLE novel_chapter ADD COLUMN {name} {definition} AFTER actual_summary"))
                added = True
    return added


def main() -> None:
    engine = get_engine()
    try:
        print("章节形态字段已添加" if migrate(engine) else "章节形态字段已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
