-- 大纲规划台账快照（P3 后续：记录某卷规划时抽取到的上一卷状态）。
-- 幂等：CREATE TABLE IF NOT EXISTS，可重复执行。
CREATE TABLE IF NOT EXISTS app_outline_ledger (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '台账快照主键',
    project_id BIGINT UNSIGNED NOT NULL COMMENT '所属小说项目',
    volume_number INT UNSIGNED NOT NULL COMMENT '目标卷号',
    ledger JSON NOT NULL COMMENT '规划时抽取的上一卷台账',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_outline_ledger_volume (project_id, volume_number),
    CONSTRAINT fk_outline_ledger_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='大纲规划台账快照';
