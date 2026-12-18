"""Create the persistent consistency issue lifecycle table (idempotent)."""

from dotenv import load_dotenv
from sqlalchemy import inspect, text

from db.connection import get_engine

DDL = """
CREATE TABLE IF NOT EXISTS app_consistency_issue (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '一致性问题生命周期主键',
    project_id BIGINT UNSIGNED NOT NULL COMMENT '所属小说项目 ID',
    fingerprint CHAR(64) NOT NULL COMMENT '问题去重指纹',
    source VARCHAR(16) NOT NULL DEFAULT 'model' COMMENT 'model/canon',
    severity VARCHAR(16) NOT NULL COMMENT 'major/minor',
    category VARCHAR(64) NOT NULL DEFAULT '' COMMENT '问题类别',
    title VARCHAR(500) NOT NULL COMMENT '问题标题',
    payload LONGTEXT NOT NULL COMMENT '完整问题快照 JSON',
    evidence_chapter_ids LONGTEXT NOT NULL COMMENT '证据章节 ID JSON',
    status VARCHAR(16) NOT NULL DEFAULT 'open' COMMENT 'open/accepted/fixing/resolved/waived/stale',
    first_seen_job_id VARCHAR(64) NOT NULL COMMENT '首次发现任务 ID',
    last_seen_job_id VARCHAR(64) NOT NULL COMMENT '最近验证任务 ID',
    first_seen_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    resolved_at TIMESTAMP NULL,
    waived_by BIGINT UNSIGNED NULL COMMENT '豁免操作人',
    waived_reason LONGTEXT NULL COMMENT '豁免原因',
    waived_at TIMESTAMP NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_consistency_issue_project_fingerprint (project_id, fingerprint),
    KEY idx_consistency_issue_status (project_id, status, severity),
    CONSTRAINT fk_consistency_issue_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE,
    CONSTRAINT fk_consistency_issue_waiver FOREIGN KEY (waived_by) REFERENCES app_account(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='一致性问题持久化与生命周期'
"""


def migrate_schema(engine) -> bool:
    inspector = inspect(engine)
    if inspector.has_table("app_consistency_issue"):
        return False
    if not all(inspector.has_table(name) for name in ("novel_project", "app_account")):
        raise ValueError("请先初始化账号与小说主表")
    with engine.begin() as connection:
        connection.execute(text(DDL))
    return True


def main() -> None:
    load_dotenv()
    engine = get_engine()
    try:
        print("一致性问题表已创建" if migrate_schema(engine) else "一致性问题表已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
