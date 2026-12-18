"""Create the canonical assertion ledger table (additive and idempotent)."""

from dotenv import load_dotenv
from sqlalchemy import inspect

from db.canon_assertions import canon_assertion
from db.connection import get_engine


def migrate_schema(engine) -> bool:
    inspector = inspect(engine)
    if inspector.has_table(canon_assertion.name):
        return False
    if not all(inspector.has_table(name) for name in ("novel_project", "novel_chapter")):
        raise ValueError("请先初始化小说主表，再创建正典账本")
    canon_assertion.create(engine, checkfirst=True)
    return True


def main() -> None:
    load_dotenv()
    engine = get_engine()
    try:
        print("正典断言账本表已创建" if migrate_schema(engine) else "正典断言账本表已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
