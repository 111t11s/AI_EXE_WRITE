"""Bind novel_chapter to an optional plot beat."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    columns = {column["name"] for column in inspect(engine).get_columns("novel_chapter")}
    if "plot_beat_id" not in columns:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "ALTER TABLE novel_chapter ADD COLUMN plot_beat_id BIGINT UNSIGNED NULL "
                "COMMENT '绑定的剧情节点 ID' AFTER volume_id")
        return True
    return False


def main() -> None:
    engine = get_engine()
    try:
        print("章节剧情节点列已添加" if migrate(engine) else "章节剧情节点列已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
