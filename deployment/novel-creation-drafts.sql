-- 新建小说五阶段草稿：保存后可在后续会话续接。老库执行一次（IF NOT EXISTS 可重复执行）；新库由 db/schema.sql 创建。
CREATE TABLE IF NOT EXISTS app_novel_creation_draft (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '新建小说草稿主键',
    account_id BIGINT UNSIGNED NOT NULL COMMENT '所属账号',
    title VARCHAR(200) NOT NULL DEFAULT '' COMMENT '作品名称（列表展示用，可为空）',
    stage TINYINT UNSIGNED NOT NULL DEFAULT 1 COMMENT '当前阶段 1-5',
    payload LONGTEXT NOT NULL COMMENT '五阶段草稿 JSON（表单、模板选择、对话、阶段构造）',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_novel_creation_draft_account (account_id, updated_at),
    CONSTRAINT fk_novel_creation_draft_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='新建小说流程草稿';
