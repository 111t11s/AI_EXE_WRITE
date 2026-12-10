-- 创作工作台：世界观种子逐题草稿，用于随时保存/续填。
ALTER TABLE app_creation_plan
    ADD COLUMN seed_draft LONGTEXT NULL COMMENT '世界观种子逐题草稿 JSON'
    AFTER allocation;
