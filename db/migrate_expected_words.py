"""为 novel_project 增加全书预期字数（可重复执行）。"""

from sqlalchemy import inspect, text

from db.connection import get_engine


def ensure(engine) -> bool:
    """Run an idempotent startup migration for the expected-word column."""
    columns = {column["name"] for column in inspect(engine).get_columns("novel_project")}
    if "target_word_count" in columns:
        return False
    with engine.begin() as connection:
        connection.execute(text(
            "ALTER TABLE novel_project ADD COLUMN target_word_count INT UNSIGNED NOT NULL DEFAULT 0 "
            "COMMENT '全书预期字数'"))
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("target_word_count 已添加" if ensure(engine) else "target_word_count 已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
