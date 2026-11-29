"""为生成任务增加原始请求字段（可重复执行）。"""

from sqlalchemy import inspect, text

from db.connection import get_engine


def main() -> None:
    engine = get_engine()
    try:
        columns = {column["name"] for column in inspect(engine).get_columns("app_generation_job")}
        if "request" in columns:
            print("request 已存在")
            return
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE app_generation_job ADD COLUMN request LONGTEXT NULL AFTER truncated"))
        print("request 已添加")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
