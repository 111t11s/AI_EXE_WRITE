-- 设定与事实词典表；可重复执行。
-- 记录跨章节不能改口的硬事实（年龄、时间线、金额、人数、物品归属、承诺与代价），
-- 上一章的行文事实由事后摘要抽取，后续章节生成时注入，避免现场编数字。
-- ⚠️ 顺序：先执行本文件，再部署/重启新代码——新代码会读写这张表，缺表会让正文生成 500。
-- 执行：sudo mysql --default-character-set=utf8mb4 AI_TEXT < deployment/novel-fact.sql
-- 验证：SHOW TABLES LIKE 'novel_fact';  应返回 1 行

CREATE TABLE IF NOT EXISTS novel_fact (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    project_id BIGINT UNSIGNED NOT NULL,
    name VARCHAR(200) NOT NULL COMMENT '事实名：年龄/时间线/物品归属等',
    category VARCHAR(32) NOT NULL DEFAULT 'number' COMMENT '分类：number/timeline/item/term/promise/other',
    value VARCHAR(500) NOT NULL DEFAULT '' COMMENT '具体数值或表述',
    first_chapter BIGINT UNSIGNED NULL COMMENT '首现章节号',
    known VARCHAR(1000) NOT NULL DEFAULT '' COMMENT '读者已知',
    truth LONGTEXT NULL COMMENT '完整真相',
    reveal_chapter BIGINT UNSIGNED NULL COMMENT '计划揭示章节号',
    status VARCHAR(16) NOT NULL DEFAULT 'active' COMMENT 'active/revealed/abandoned',
    source VARCHAR(16) NOT NULL DEFAULT 'chapter' COMMENT 'chapter/manual',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_fact_project_name (project_id, name),
    KEY idx_fact_project_category (project_id, category),
    CONSTRAINT fk_fact_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='设定与事实词典';
