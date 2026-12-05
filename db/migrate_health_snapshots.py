"""创建全书体检快照表（可重复执行）。"""

from sqlalchemy import inspect

from db.connection import get_engine
from db.health_reports import health_snapshot


def migrate(engine) -> bool:
    if inspect(engine).has_table(health_snapshot.name):
        return False
    if not inspect(engine).has_table("novel_project"):
        raise ValueError("请先导入 db/schema.sql 初始化小说表")
    health_snapshot.create(engine, checkfirst=True)
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("体检快照表已创建" if migrate(engine) else "体检快照表已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
