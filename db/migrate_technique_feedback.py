"""技法反馈闭环字段（可重复执行）。

- novel_chapter.technique_ids：本章注入过的技法 ID，审读时据此判断是否落地
- app_analysis_technique.injected_count / adopted_count：累计注入与落地次数，用于排序降权
"""

from sqlalchemy import inspect, text

from db.connection import get_engine

CHAPTER_COLUMNS = {
    "technique_ids": "JSON NULL COMMENT '本章注入的参考技法 ID 列表'",
}
TECHNIQUE_COLUMNS = {
    "injected_count": "INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '被注入到正文的次数'",
    "adopted_count": "INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '审读判定为已落地的次数'",
}


def migrate(engine) -> bool:
    added = False
    chapter = {column["name"] for column in inspect(engine).get_columns("novel_chapter")}
    with engine.begin() as connection:
        for name, definition in CHAPTER_COLUMNS.items():
            if name not in chapter:
                connection.execute(text(
                    f"ALTER TABLE novel_chapter ADD COLUMN {name} {definition} AFTER hook_strength"))
                added = True
    technique = {column["name"] for column in inspect(engine).get_columns("app_analysis_technique")}
    with engine.begin() as connection:
        for name, definition in TECHNIQUE_COLUMNS.items():
            if name not in technique:
                connection.execute(text(
                    f"ALTER TABLE app_analysis_technique ADD COLUMN {name} {definition} AFTER source"))
                added = True
    return added


def main() -> None:
    engine = get_engine()
    try:
        print("技法反馈字段已添加" if migrate(engine) else "技法反馈字段已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
