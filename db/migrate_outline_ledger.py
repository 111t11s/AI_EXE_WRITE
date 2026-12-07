"""创建大纲规划台账快照表（可重复执行）。"""

from sqlalchemy import inspect

from db.connection import get_engine
from db.outline_ledger import outline_ledger


def migrate(engine) -> bool:
    if inspect(engine).has_table("app_outline_ledger"):
        return False
    outline_ledger.metadata.create_all(engine, tables=[outline_ledger])
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("台账快照表已创建" if migrate(engine) else "台账快照表已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
