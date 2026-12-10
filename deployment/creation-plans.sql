-- 创作工作台：项目计划与实体草稿。老库执行一次；新库由 db/schema.sql 创建。
CREATE TABLE IF NOT EXISTS app_creation_plan (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '创作工作台主键',
    account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
    project_id BIGINT UNSIGNED NOT NULL COMMENT '所属小说项目',
    stage VARCHAR(20) NOT NULL DEFAULT 'world_seed' COMMENT '阶段：world_seed/factions/characters/discuss/allocate/done',
    total_word_count INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '全书总字数',
    volume_ratio VARCHAR(20) NOT NULL DEFAULT '' COMMENT '分卷比例，如343',
    world_seed LONGTEXT NULL COMMENT '世界观种子 JSON',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_creation_plan_project (project_id),
    KEY idx_creation_plan_account (account_id),
    CONSTRAINT fk_creation_plan_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE,
    CONSTRAINT fk_creation_plan_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='创作工作台计划';

CREATE TABLE IF NOT EXISTS app_creation_entity (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '创作实体草稿主键',
    account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
    plan_id BIGINT UNSIGNED NOT NULL COMMENT '创作计划主键',
    kind VARCHAR(20) NOT NULL COMMENT '类型：world/faction/character',
    name VARCHAR(160) NOT NULL COMMENT '实体名称',
    draft LONGTEXT NOT NULL COMMENT '实体草稿 JSON',
    version INT UNSIGNED NOT NULL DEFAULT 1 COMMENT '草稿版本',
    locked TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否定稿；定稿后才参与剧情分配',
    finalized_id BIGINT UNSIGNED NULL COMMENT '定稿后写入的正式档案 ID',
    sort_order INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '展示顺序',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_creation_entity_name (plan_id, kind, name),
    KEY idx_creation_entity_plan_kind (plan_id, kind),
    CONSTRAINT fk_creation_entity_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE,
    CONSTRAINT fk_creation_entity_plan FOREIGN KEY (plan_id) REFERENCES app_creation_plan(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='创作工作台实体草稿';
