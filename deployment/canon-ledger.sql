-- 全书正典状态账本表；可重复执行。
-- 记录结构化断言、来源章节/引文、生效区间、事实/认知/传闻分层与状态迁移。
-- 执行：sudo mysql --default-character-set=utf8mb4 AI_TEXT < deployment/canon-ledger.sql
-- 验证：SHOW TABLES LIKE 'novel_canon_assertion';  应返回 1 行

CREATE TABLE IF NOT EXISTS novel_canon_assertion (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '正典断言主键',
    project_id BIGINT UNSIGNED NOT NULL COMMENT '所属小说项目 ID',
    entity_type VARCHAR(32) NOT NULL COMMENT '实体类型 character/item/place/faction/promise/timeline/fact/term',
    entity_key VARCHAR(200) NOT NULL COMMENT '实体稳定键：人物 ID 或业务键',
    entity_name VARCHAR(200) NOT NULL DEFAULT '' COMMENT '实体展示名',
    attribute VARCHAR(64) NOT NULL COMMENT '属性：life_status/owner/quantity/deadline_chapter/current_state 等',
    value LONGTEXT NOT NULL COMMENT '属性值；按 attribute 约定语义',
    valid_from_chapter INT NULL COMMENT '生效起始章号',
    valid_to_chapter INT NULL COMMENT '失效章号；空表示尚未失效',
    source_chapter_id BIGINT UNSIGNED NULL COMMENT '证据来源章节 ID',
    source_quote LONGTEXT NOT NULL COMMENT '证据正文原句',
    origin VARCHAR(32) NOT NULL DEFAULT 'manual' COMMENT 'blueprint/outline/summary/progress/fact/chapter/manual',
    validity_kind VARCHAR(32) NOT NULL DEFAULT 'fact' COMMENT 'fact/belief/rumor/plan',
    status VARCHAR(16) NOT NULL DEFAULT 'candidate' COMMENT 'candidate/established/superseded/rejected',
    confidence FLOAT NOT NULL DEFAULT 1 COMMENT '抽取置信度',
    supersedes_id BIGINT UNSIGNED NULL COMMENT '替代的旧断言 ID',
    fingerprint CHAR(64) NOT NULL COMMENT '幂等指纹',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    PRIMARY KEY (id),
    UNIQUE KEY uk_canon_project_fingerprint (project_id, fingerprint),
    KEY idx_canon_project_entity (project_id, entity_type, entity_key),
    KEY idx_canon_project_status (project_id, status),
    CONSTRAINT fk_canon_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE,
    CONSTRAINT fk_canon_source_chapter FOREIGN KEY (source_chapter_id) REFERENCES novel_chapter(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='全书正典状态账本断言';
