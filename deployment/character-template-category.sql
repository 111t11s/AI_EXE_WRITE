-- 角色模板库：模板分类。
-- 可重复执行：列已存在时跳过。
SET @template_category_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_character_template'
      AND column_name = 'category'
);
SET @template_category_sql := IF(
    @template_category_exists = 0,
    "ALTER TABLE app_character_template ADD COLUMN category VARCHAR(20) NOT NULL DEFAULT '其他' COMMENT '模板分类：主角/反派/女主/配角/角色魅力/其他' AFTER source",
    "SELECT 'category already exists'"
);
PREPARE template_category_stmt FROM @template_category_sql;
EXECUTE template_category_stmt;
DEALLOCATE PREPARE template_category_stmt;
