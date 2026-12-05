"""为小说项目补充「全书文风基准」字段（可重复执行）。

文风基准包含：文风指纹、2 段基准段落、负面清单，以及第 1 章定稿后回填的校准段落。
正文生成时注入 prompt，用来稳定语感、句长和叙述距离。
"""

from sqlalchemy import inspect, text

from db.connection import get_engine

COLUMN = ("style_baseline",
          "JSON NULL COMMENT '全书文风基准：指纹/基准段落/负面清单/第1章校准段落'")


def migrate(engine) -> bool:
    existing = {column["name"] for column in inspect(engine).get_columns("novel_project")}
    name, definition = COLUMN
    if name in existing:
        return False
    with engine.begin() as connection:
        connection.execute(text(f"ALTER TABLE novel_project ADD COLUMN {name} {definition} AFTER is_public"))
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("文风基准字段已添加" if migrate(engine) else "文风基准字段已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
