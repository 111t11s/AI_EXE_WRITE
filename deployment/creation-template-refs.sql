-- 创作计划：选中的角色/剧情模板引用。
SET @template_refs_exists := (
  SELECT COUNT(*) FROM information_schema.columns
  WHERE table_schema = DATABASE() AND table_name = 'app_creation_plan' AND column_name = 'template_refs'
);
SET @template_refs_sql := IF(@template_refs_exists = 0,
  "ALTER TABLE app_creation_plan ADD COLUMN template_refs LONGTEXT NULL COMMENT '选中的角色/剧情模板 ID JSON' AFTER seed_draft",
  "SELECT 'template_refs already exists'");
PREPARE template_refs_stmt FROM @template_refs_sql;
EXECUTE template_refs_stmt;
DEALLOCATE PREPARE template_refs_stmt;
