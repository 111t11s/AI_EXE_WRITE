-- 角色模板库：新增技能档案字段（没有技能的角色可以留空）。
-- 可重复执行：列已存在时跳过。
SET @template_skills_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_character_template'
      AND column_name = 'skills'
);
SET @template_skills_sql := IF(
    @template_skills_exists = 0,
    "ALTER TABLE app_character_template ADD COLUMN skills TEXT NOT NULL COMMENT '技能档案' AFTER charm",
    "SELECT 'skills already exists'"
);
PREPARE template_skills_stmt FROM @template_skills_sql;
EXECUTE template_skills_stmt;
DEALLOCATE PREPARE template_skills_stmt;
