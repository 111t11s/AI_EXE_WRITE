"""Add story_threads/arcs JSON columns to app_plot_template."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    columns = {column["name"] for column in inspect(engine).get_columns("app_plot_template")}
    changed = False
    with engine.begin() as connection:
        if "story_threads" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE app_plot_template ADD COLUMN story_threads LONGTEXT NOT NULL "
                "COMMENT '剧情线程 JSON' AFTER nodes")
            changed = True
        if "arcs" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE app_plot_template ADD COLUMN arcs LONGTEXT NOT NULL "
                "COMMENT '剧情篇章 JSON' AFTER story_threads")
            changed = True
        if "promise" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE app_plot_template ADD COLUMN promise LONGTEXT NOT NULL "
                "COMMENT '读者承诺 JSON' AFTER arcs")
            changed = True
    return changed


def main() -> None:
    engine = get_engine()
    try:
        print("剧情模板篇章/线程列已添加" if migrate(engine) else "剧情模板篇章/线程列已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
