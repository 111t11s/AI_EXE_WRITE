-- 创作工作台 P4：实体版本历史与讨论记录。老库执行一次；新库由 db/schema.sql 创建。
CREATE TABLE IF NOT EXISTS app_creation_entity_version (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '实体版本主键',
    account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
    entity_id BIGINT UNSIGNED NOT NULL COMMENT '实体草稿主键',
    version INT UNSIGNED NOT NULL COMMENT '版本号',
    draft LONGTEXT NOT NULL COMMENT '该版本草稿 JSON',
    source VARCHAR(20) NOT NULL DEFAULT 'manual' COMMENT '来源：generated/manual/rewrite/discussion/restore',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_creation_entity_version (entity_id, version),
    KEY idx_creation_entity_version_account (account_id),
    CONSTRAINT fk_creation_entity_version_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE,
    CONSTRAINT fk_creation_entity_version_entity FOREIGN KEY (entity_id) REFERENCES app_creation_entity(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='创作实体版本历史';

CREATE TABLE IF NOT EXISTS app_creation_message (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '讨论消息主键',
    account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
    plan_id BIGINT UNSIGNED NOT NULL COMMENT '创作计划主键',
    entity_id BIGINT UNSIGNED NOT NULL COMMENT '实体草稿主键',
    role VARCHAR(20) NOT NULL COMMENT '角色：user/assistant',
    content LONGTEXT NOT NULL COMMENT '消息内容',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_creation_message_entity (entity_id, id),
    CONSTRAINT fk_creation_message_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE,
    CONSTRAINT fk_creation_message_plan FOREIGN KEY (plan_id) REFERENCES app_creation_plan(id) ON DELETE CASCADE,
    CONSTRAINT fk_creation_message_entity FOREIGN KEY (entity_id) REFERENCES app_creation_entity(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='创作实体讨论记录';

-- 给 P3 已有的实体补一条当前版本快照；已有同版本记录则跳过。
INSERT INTO app_creation_entity_version (account_id, entity_id, version, draft, source, created_at)
SELECT e.account_id, e.id, e.version, e.draft, 'generated', e.updated_at
FROM app_creation_entity AS e
WHERE NOT EXISTS (
    SELECT 1 FROM app_creation_entity_version AS v
    WHERE v.entity_id = e.id AND v.version = e.version
);
