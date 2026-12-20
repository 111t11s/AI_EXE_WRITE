"""为 app_character_template 增加角色定位、功能标签与主角候选列，并映射旧分类（可重复执行）。"""

from sqlalchemy import inspect, text

from db.connection import get_engine

COLUMNS = (
    ("role_position", "VARCHAR(20) NOT NULL DEFAULT '' COMMENT '角色定位：主角/核心角色/配角/背景群像' AFTER category"),
    ("role_functions", "TEXT NOT NULL COMMENT '角色功能标签 JSON' AFTER role_position"),
    ("lead_candidate", "TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否可作主角候选' AFTER role_functions"),
)

BACKFILL_SQL = """
UPDATE app_character_template
SET role_position = CASE category
        WHEN '主角' THEN '主角'
        WHEN '女主' THEN '核心角色'
        WHEN '反派' THEN '核心角色'
        WHEN '配角' THEN '配角'
        ELSE '背景群像'
    END,
    role_functions = CASE category
        WHEN '女主' THEN '["女主"]'
        WHEN '反派' THEN '["反派·对手"]'
        WHEN '其他' THEN '["其他"]'
        ELSE '[]'
    END,
    lead_candidate = CASE category WHEN '主角' THEN 1 ELSE 0 END
WHERE role_position = ''
"""


def migrate(engine) -> bool:
    inspector = inspect(engine)
    if not inspector.has_table("app_character_template"):
        raise ValueError("缺少表 app_character_template，请先运行 db/schema.sql")
    added = False
    existing = {column["name"] for column in inspector.get_columns("app_character_template")}
    for name, definition in COLUMNS:
        if name in existing:
            continue
        with engine.begin() as connection:
            connection.execute(text(f"ALTER TABLE app_character_template ADD COLUMN {name} {definition}"))
        added = True
    with engine.begin() as connection:
        connection.execute(text(BACKFILL_SQL))
        connection.execute(text(
            "ALTER TABLE app_character_template MODIFY COLUMN role_position VARCHAR(20) "
            "NOT NULL DEFAULT '配角' COMMENT '角色定位：主角/核心角色/配角/背景群像'"))
    return added


def main() -> None:
    engine = get_engine()
    try:
        print("角色模板分类列已添加" if migrate(engine) else "角色模板分类列已存在，旧分类已完成映射")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
