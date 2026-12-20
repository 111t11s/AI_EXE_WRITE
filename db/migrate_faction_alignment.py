"""为 novel_faction 与 app_faction_template 增加立场与行事方式列（可重复执行）。"""

from sqlalchemy import inspect, text

from db.connection import get_engine

COLUMNS = (
    ("alignment", "VARCHAR(20) NOT NULL DEFAULT '' COMMENT '势力立场：绝对正义/结果正义/中立/利己之恶/绝对邪恶' AFTER faction_type"),
    ("behavior", "VARCHAR(16) NOT NULL DEFAULT '' COMMENT '行事方式：守序/务实/混乱' AFTER alignment"),
)


def migrate(engine) -> bool:
    inspector = inspect(engine)
    added = False
    for table_name in ("novel_faction", "app_faction_template"):
        if not inspector.has_table(table_name):
            hint = ("python -m db.migrate_faction_templates" if table_name == "app_faction_template"
                    else "db/schema.sql")
            raise ValueError(f"缺少表 {table_name}，请先运行 {hint}")
        existing = {column["name"] for column in inspector.get_columns(table_name)}
        for name, definition in COLUMNS:
            if name in existing:
                continue
            with engine.begin() as connection:
                connection.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {name} {definition}"))
            added = True
    return added


def main() -> None:
    engine = get_engine()
    try:
        print("势力立场与行事方式列已添加" if migrate(engine) else "势力立场与行事方式列已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
