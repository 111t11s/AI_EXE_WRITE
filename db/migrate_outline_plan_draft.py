"""创建大纲规划草稿表（可重复执行）。"""

from sqlalchemy import inspect

from db.connection import get_engine
from db.outline_plan_draft import outline_plan_draft


def migrate(engine) -> bool:
    if inspect(engine).has_table("app_outline_plan_draft"):
        return False
    outline_plan_draft.metadata.create_all(engine, tables=[outline_plan_draft])
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("规划草稿表已创建" if migrate(engine) else "规划草稿表已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
