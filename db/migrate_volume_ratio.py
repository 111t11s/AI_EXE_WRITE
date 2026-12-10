"""Add the per-project volume ratio used to split the whole-book word budget."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    """Add novel_project.volume_ratio; return True when a column was added."""
    inspector = inspect(engine)
    if not inspector.has_table("novel_project"):
        raise ValueError("请先导入 db/schema.sql 初始化小说表")
    columns = {column["name"] for column in inspector.get_columns("novel_project")}
    if "volume_ratio" in columns:
        return False
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "ALTER TABLE novel_project ADD COLUMN volume_ratio VARCHAR(20) NOT NULL DEFAULT '' "
            "COMMENT '分卷字数权重串，如343/352/3223' AFTER target_word_count")
    return True


def main() -> None:
    engine = get_engine()
    try:
        added = migrate(engine)
        print("volume_ratio 已就绪" if added else "volume_ratio 已存在，无需迁移")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
