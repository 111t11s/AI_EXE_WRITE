"""Create the versioned book-plan table (idempotent)."""

from dotenv import load_dotenv
from sqlalchemy import inspect, text

from db.connection import get_engine

DDL = """
CREATE TABLE IF NOT EXISTS novel_book_plan (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '全书蓝图版本主键',
    project_id BIGINT UNSIGNED NOT NULL COMMENT '所属小说项目 ID',
    version_no INT UNSIGNED NOT NULL COMMENT '蓝图版本号',
    end_condition TEXT NOT NULL COMMENT '全书完结条件（自然语言）',
    required_end_phrases JSON NOT NULL COMMENT '终章必须出现的短语 JSON 数组',
    forbidden_end_phrases JSON NOT NULL COMMENT '终章禁止出现的短语 JSON 数组',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '最后更新时间',
    PRIMARY KEY (id),
    UNIQUE KEY uk_book_plan_version (project_id, version_no),
    KEY idx_book_plan_project (project_id),
    CONSTRAINT fk_book_plan_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='全书蓝图版本与终章检查约束'
"""


def migrate_schema(engine) -> bool:
    inspector = inspect(engine)
    if inspector.has_table("novel_book_plan"):
        return False
    if not inspector.has_table("novel_project"):
        raise ValueError("请先初始化小说主表")
    with engine.begin() as connection:
        connection.execute(text(DDL))
    return True


def main() -> None:
    load_dotenv()
    engine = get_engine()
    try:
        print("全书蓝图表已创建" if migrate_schema(engine) else "全书蓝图表已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
