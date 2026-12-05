"""创建设定与事实词典表（可重复执行）。"""

from sqlalchemy import inspect

from db.connection import get_engine
from db.facts import fact


def migrate(engine) -> bool:
    if inspect(engine).has_table(fact.name):
        return False
    if not inspect(engine).has_table("novel_project"):
        raise ValueError("请先导入 db/schema.sql 初始化小说表")
    fact.create(engine, checkfirst=True)
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("设定与事实词典表已创建" if migrate(engine) else "设定与事实词典表已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
