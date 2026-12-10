-- 创作工作台P10：记录实体已同步到正式档案的草稿版本。
ALTER TABLE app_creation_entity
    ADD COLUMN finalized_version INT UNSIGNED NOT NULL DEFAULT 0
    COMMENT '已同步到正式档案的草稿版本'
    AFTER finalized_id;
