"""Add phase/target_words/next_volume_foreshadow to novel_plot_beat."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    columns = {column["name"] for column in inspect(engine).get_columns("novel_plot_beat")}
    added = False
    with engine.begin() as connection:
        if "phase" not in columns:
            connection.exec_driver_sql("ALTER TABLE novel_plot_beat ADD COLUMN phase VARCHAR(20) NOT NULL DEFAULT '过渡'")
            added = True
        if "target_words" not in columns:
            connection.exec_driver_sql("ALTER TABLE novel_plot_beat ADD COLUMN target_words INT UNSIGNED NOT NULL DEFAULT 0")
            added = True
        if "next_volume_foreshadow" not in columns:
            connection.exec_driver_sql("ALTER TABLE novel_plot_beat ADD COLUMN next_volume_foreshadow TEXT NULL")
            added = True
    return added


def main() -> None:
    engine = get_engine()
    try:
        print("剧情节点字段已添加" if migrate(engine) else "剧情节点字段已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
