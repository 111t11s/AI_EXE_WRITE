"""Add app_character_template.charm for character charm details."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    columns = {column["name"] for column in inspect(engine).get_columns("app_character_template")}
    added = False
    if "charm" not in columns:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "ALTER TABLE app_character_template ADD COLUMN charm TEXT NOT NULL "
                "COMMENT '角色魅力' AFTER appeal")
        added = True
    # 「角色魅力」是人物详情字段，不是角色类型；把上一轮可能写入的分类值回退为「其他」。
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "UPDATE app_character_template SET category = '其他' WHERE category = '角色魅力'")
    return added


def main() -> None:
    engine = get_engine()
    try:
        print("角色模板角色魅力列已添加" if migrate(engine) else "角色模板角色魅力列已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
