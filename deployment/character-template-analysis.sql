-- 角色模板库：保存人物分析思路。
-- 可重复执行：列已存在时跳过。
SET @template_analysis_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_character_template'
      AND column_name = 'analysis'
);
SET @template_analysis_sql := IF(
    @template_analysis_exists = 0,
    "ALTER TABLE app_character_template ADD COLUMN analysis TEXT NOT NULL COMMENT '人物分析思路' AFTER source_url",
    "SELECT 'analysis already exists'"
);
PREPARE template_analysis_stmt FROM @template_analysis_sql;
EXECUTE template_analysis_stmt;
DEALLOCATE PREPARE template_analysis_stmt;
