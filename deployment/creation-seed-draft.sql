-- 创作工作台：世界观种子逐题草稿，用于随时保存/续填。
-- 可重复执行：列已存在时跳过。
SET @seed_draft_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_creation_plan'
      AND column_name = 'seed_draft'
);
SET @seed_draft_sql := IF(
    @seed_draft_exists = 0,
    "ALTER TABLE app_creation_plan ADD COLUMN seed_draft LONGTEXT NULL COMMENT '世界观种子逐题草稿 JSON' AFTER allocation",
    "SELECT 'seed_draft already exists'"
);
PREPARE seed_draft_stmt FROM @seed_draft_sql;
EXECUTE seed_draft_stmt;
DEALLOCATE PREPARE seed_draft_stmt;
