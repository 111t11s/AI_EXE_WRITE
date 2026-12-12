"""Add app_plot_template.template_type for reusable public plot patterns."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    columns = {column["name"] for column in inspect(engine).get_columns("app_plot_template")}
    if "template_type" in columns:
        return False
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "ALTER TABLE app_plot_template ADD COLUMN template_type VARCHAR(20) NOT NULL "
            "DEFAULT '完整剧情' COMMENT '完整剧情/开头模板/过渡模板/副本探索模板' AFTER genre")
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("剧情模板分类列已添加" if migrate(engine) else "剧情模板分类列已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
