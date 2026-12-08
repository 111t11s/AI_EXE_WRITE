-- 大纲规划草稿：保存方向/骨架/需求单/简报的中间状态，支持刷新后继续。
-- 幂等：CREATE TABLE IF NOT EXISTS，可重复执行。
CREATE TABLE IF NOT EXISTS app_outline_plan_draft (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '规划草稿主键',
    project_id BIGINT UNSIGNED NOT NULL COMMENT '所属小说项目',
    volume_number INT UNSIGNED NOT NULL COMMENT '目标卷号',
    stage VARCHAR(20) NOT NULL COMMENT '进度：direction/skeleton/requirements/brief/done',
    state JSON NOT NULL COMMENT '方向/骨架/需求单/简报快照',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_outline_plan_draft_volume (project_id, volume_number),
    CONSTRAINT fk_outline_plan_draft_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='大纲规划草稿';
