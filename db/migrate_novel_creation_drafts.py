"""创建新建小说草稿表（可重复执行）。"""

from sqlalchemy import inspect

from db.connection import get_engine
from db.novel_creation_drafts import novel_creation_draft


def migrate(engine) -> bool:
    if inspect(engine).has_table("app_novel_creation_draft"):
        return False
    novel_creation_draft.metadata.create_all(engine, tables=[novel_creation_draft])
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("新建小说草稿表已创建" if migrate(engine) else "新建小说草稿表已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
