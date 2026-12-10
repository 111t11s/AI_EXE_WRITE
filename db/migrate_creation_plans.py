"""Create the creation-workshop tables (idempotent)."""

from sqlalchemy import Column, Table, inspect

from db.accounts import metadata
from db.connection import get_engine
from db.creation_plans import creation_entity, creation_plan, id_type


def migrate(engine) -> bool:
    """Create missing tables; return True when anything was created."""
    before = set(inspect(engine).get_table_names())
    # novel_project 由 db/schema.sql 创建，不在 SQLAlchemy metadata 里；
    # 临时补一个只有主键的占位表，让外键能解析，迁移结束再移除。
    stub = None
    if "novel_project" not in metadata.tables:
        stub = Table("novel_project", metadata, Column("id", id_type, primary_key=True))
    try:
        creation_plan.create(engine, checkfirst=True)
        creation_entity.create(engine, checkfirst=True)
    finally:
        if stub is not None:
            metadata.remove(stub)
    after = set(inspect(engine).get_table_names())
    return bool(after - before)


def main() -> None:
    engine = get_engine()
    try:
        added = migrate(engine)
        print("创作工作台表已创建" if added else "创作工作台表已存在，无需迁移")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
