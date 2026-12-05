"""为章节补充「事后摘要」字段（可重复执行）。

事后摘要记录正文**实际发生了什么**：关键事件与后果、人物的已知/未知/误以为、
未了事项与行动条件。下一章优先用它承接，旧数据为空时回退到章节计划摘要。
"""

from sqlalchemy import inspect, text

from db.connection import get_engine

COLUMN = ("actual_summary",
          "TEXT NULL COMMENT '正文写完后生成的事后摘要（实际发生了什么）'")


def migrate(engine) -> bool:
    existing = {column["name"] for column in inspect(engine).get_columns("novel_chapter")}
    name, definition = COLUMN
    if name in existing:
        return False
    with engine.begin() as connection:
        connection.execute(text(f"ALTER TABLE novel_chapter ADD COLUMN {name} {definition} AFTER summary"))
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("章节事后摘要字段已添加" if migrate(engine) else "章节事后摘要字段已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
