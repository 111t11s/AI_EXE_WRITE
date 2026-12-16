-- 创作计划：保存新建小说五阶段确认后的构造、大纲设置与主角结构。
-- 可重复执行：列已存在时跳过。
SET @stage_constructs_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_creation_plan'
      AND column_name = 'stage_constructs'
);
SET @stage_constructs_sql := IF(
    @stage_constructs_exists = 0,
    "ALTER TABLE app_creation_plan ADD COLUMN stage_constructs LONGTEXT NULL COMMENT '新建小说五阶段构造与设置 JSON' AFTER seed_draft",
    "SELECT 'stage_constructs already exists'"
);
PREPARE stage_constructs_stmt FROM @stage_constructs_sql;
EXECUTE stage_constructs_stmt;
DEALLOCATE PREPARE stage_constructs_stmt;
