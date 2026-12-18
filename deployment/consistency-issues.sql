-- 一致性问题持久化与生命周期表；可重复执行。
-- 记录去重指纹、严重级别、证据章节、状态（open/accepted/fixing/resolved/waived/stale）、首次/最近发现任务与豁免记录。
-- 执行：sudo mysql --default-character-set=utf8mb4 AI_TEXT < deployment/consistency-issues.sql
-- 验证：SHOW TABLES LIKE 'app_consistency_issue';  应返回 1 行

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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='一致性问题持久化与生命周期';
