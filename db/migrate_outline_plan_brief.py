"""为大纲分卷补充「规划简报」字段（可重复执行）。

简报保存 P1/P2 规划流程确认过的方向、骨架、必含事件、角色与势力需求，
供大纲重写、角色补充和后续排查使用。
"""

from sqlalchemy import inspect, text

from db.connection import get_engine

COLUMN = ("plan_brief",
          "JSON NULL COMMENT '本卷规划简报（方向/骨架/必含事件/角色与势力需求）'")


def migrate(engine) -> bool:
    existing = {column["name"] for column in inspect(engine).get_columns("novel_outline_volume")}
    name, definition = COLUMN
    if name in existing:
        return False
    with engine.begin() as connection:
        connection.execute(text(
            f"ALTER TABLE novel_outline_volume ADD COLUMN {name} {definition} AFTER plot_progression"))
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("规划简报表字段已添加" if migrate(engine) else "规划简报表字段已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
