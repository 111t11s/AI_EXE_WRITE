-- 账号主模型：每个账号可单独设置主模型，NULL 表示跟随系统默认模型。
-- 可重复执行：列已存在时跳过。
SET @default_model_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_account'
      AND column_name = 'default_model'
);
SET @default_model_sql := IF(
    @default_model_exists = 0,
    "ALTER TABLE app_account ADD COLUMN default_model VARCHAR(40) NULL COMMENT '账号主模型配置 ID，NULL 表示跟随系统默认' AFTER is_admin",
    "SELECT 'default_model already exists'"
);
PREPARE default_model_stmt FROM @default_model_sql;
EXECUTE default_model_stmt;
DEALLOCATE PREPARE default_model_stmt;
