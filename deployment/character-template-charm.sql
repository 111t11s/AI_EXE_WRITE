-- 角色模板库：保存角色魅力详细信息。
-- 可重复执行：列已存在时跳过。
SET @template_charm_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_character_template'
      AND column_name = 'charm'
);
SET @template_charm_sql := IF(
    @template_charm_exists = 0,
    "ALTER TABLE app_character_template ADD COLUMN charm TEXT NOT NULL COMMENT '角色魅力' AFTER appeal",
    "SELECT 'charm already exists'"
);
PREPARE template_charm_stmt FROM @template_charm_sql;
EXECUTE template_charm_stmt;
DEALLOCATE PREPARE template_charm_stmt;

-- 「角色魅力」是人物详情字段，不是角色类型；把上一轮可能写入的分类值回退为「其他」。
UPDATE app_character_template SET category = '其他' WHERE category = '角色魅力';
