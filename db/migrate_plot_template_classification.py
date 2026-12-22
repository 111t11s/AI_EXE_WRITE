"""Add classification and expected word-count fields to app_plot_template."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    columns = {column["name"] for column in inspect(engine).get_columns("app_plot_template")}
    changed = False
    with engine.begin() as connection:
        if "plot_scope" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE app_plot_template ADD COLUMN plot_scope VARCHAR(20) NOT NULL "
                "COMMENT '剧情范围：整书主线/卷级主线/阶段篇章/支线副本' AFTER genre")
            changed = True
        if "plot_functions" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE app_plot_template ADD COLUMN plot_functions LONGTEXT NOT NULL "
                "COMMENT '剧情作用 JSON' AFTER plot_scope")
            changed = True
        if "applicable_stages" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE app_plot_template ADD COLUMN applicable_stages LONGTEXT NOT NULL "
                "COMMENT '适用阶段 JSON' AFTER plot_functions")
            changed = True
        if "conflict_scale" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE app_plot_template ADD COLUMN conflict_scale VARCHAR(20) NOT NULL "
                "COMMENT '冲突层级：个人/组织/体制/世界/规则' AFTER applicable_stages")
            changed = True
        if "expected_words_min" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE app_plot_template ADD COLUMN expected_words_min INT UNSIGNED NOT NULL DEFAULT 0 "
                "COMMENT '预计正文最少字数' AFTER conflict_scale")
            changed = True
        if "expected_words_max" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE app_plot_template ADD COLUMN expected_words_max INT UNSIGNED NOT NULL DEFAULT 0 "
                "COMMENT '预计正文最多字数' AFTER expected_words_min")
            changed = True
        if "expected_words_basis" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE app_plot_template ADD COLUMN expected_words_basis TEXT NOT NULL "
                "COMMENT '预计字数估算依据' AFTER expected_words_max")
            changed = True
    return changed


def main() -> None:
    engine = get_engine()
    try:
        print("剧情模板分类与预计字数列已添加" if migrate(engine) else "剧情模板分类与预计字数列已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
