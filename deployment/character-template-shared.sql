-- 角色模板库：共享给全账号。
-- 可重复执行：列已存在时跳过。
SET @template_shared_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_character_template'
      AND column_name = 'is_shared'
);
SET @template_shared_sql := IF(
    @template_shared_exists = 0,
    "ALTER TABLE app_character_template ADD COLUMN is_shared TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否共享给全账号' AFTER injected_count",
    "SELECT 'is_shared already exists'"
);
PREPARE template_shared_stmt FROM @template_shared_sql;
EXECUTE template_shared_stmt;
DEALLOCATE PREPARE template_shared_stmt;
