-- 全书体检快照表；可重复执行。
-- 每次保存快照记录一次体检结果，用于历史列表、与上次对比和 Markdown 导出。
-- ⚠️ 顺序：先执行本文件，再部署/重启新代码——新代码会读写这张表，缺表会让体检接口 500。
-- 执行：sudo mysql --default-character-set=utf8mb4 AI_TEXT < deployment/health-snapshots.sql
-- 验证：SHOW TABLES LIKE 'app_health_snapshot';  应返回 1 行

CREATE TABLE IF NOT EXISTS app_health_snapshot (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    account_id BIGINT UNSIGNED NOT NULL,
    project_id BIGINT UNSIGNED NOT NULL,
    report LONGTEXT NOT NULL COMMENT '体检报告 JSON',
    chapters INT UNSIGNED NOT NULL DEFAULT 0,
    written INT UNSIGNED NOT NULL DEFAULT 0,
    words BIGINT UNSIGNED NOT NULL DEFAULT 0,
    fix_count INT UNSIGNED NOT NULL DEFAULT 0,
    advise_count INT UNSIGNED NOT NULL DEFAULT 0,
    note_count INT UNSIGNED NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_health_account (account_id),
    KEY idx_health_project_created (project_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='全书体检快照';
