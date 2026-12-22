"""Add conflict/faction/cast/usage analysis columns to app_plot_template."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    columns = {column["name"] for column in inspect(engine).get_columns("app_plot_template")}
    changed = False
    with engine.begin() as connection:
        if "conflict_construction" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE app_plot_template ADD COLUMN conflict_construction TEXT NOT NULL "
                "COMMENT '冲突构造' AFTER connections")
            changed = True
        if "faction_analysis" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE app_plot_template ADD COLUMN faction_analysis LONGTEXT NOT NULL "
                "COMMENT '出场势力 JSON' AFTER conflict_construction")
            changed = True
        if "cast_analysis" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE app_plot_template ADD COLUMN cast_analysis LONGTEXT NOT NULL "
                "COMMENT '出场人数与角色分工 JSON' AFTER faction_analysis")
            changed = True
        if "usage_advice" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE app_plot_template ADD COLUMN usage_advice TEXT NOT NULL "
                "COMMENT '剧情使用建议' AFTER cast_analysis")
            changed = True
    return changed


def main() -> None:
    engine = get_engine()
    try:
        print("剧情模板布局分析列已添加" if migrate(engine) else "剧情模板布局分析列已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
