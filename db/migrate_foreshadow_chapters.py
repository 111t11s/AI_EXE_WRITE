"""创建伏笔跨章链路表（可重复执行）。"""

from db.foreshadow_chapters import foreshadow_chapter
from db.connection import get_engine


def migrate(engine) -> bool:
    foreshadow_chapter.create(engine, checkfirst=True)
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("伏笔跨章链路表已就绪" if migrate(engine) else "伏笔跨章链路表已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
