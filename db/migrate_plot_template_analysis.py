"""Add app_plot_template.foreshadowing/connections for plot-layout analysis."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    columns = {column["name"] for column in inspect(engine).get_columns("app_plot_template")}
    changed = False
    with engine.begin() as connection:
        if "foreshadowing" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE app_plot_template ADD COLUMN foreshadowing TEXT NOT NULL "
                "COMMENT '伏笔揭示' AFTER ending")
            changed = True
        if "connections" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE app_plot_template ADD COLUMN connections TEXT NOT NULL "
                "COMMENT '剧情关联（承上启下）' AFTER foreshadowing")
            changed = True
    return changed


def main() -> None:
    engine = get_engine()
    try:
        print("剧情模板分析列已添加" if migrate(engine) else "剧情模板分析列已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
