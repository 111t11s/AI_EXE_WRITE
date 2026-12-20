-- 角色模板分类升级：叙事定位 role_position、功能标签 role_functions、可作主角候选 lead_candidate。
-- 可重复执行：列已存在时跳过；仅回填 role_position 为空的行，不覆盖用户之后手动修改的分类。
SET @character_template_role_position_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_character_template'
      AND column_name = 'role_position'
);
SET @character_template_role_position_sql := IF(
    @character_template_role_position_exists = 0,
    "ALTER TABLE app_character_template ADD COLUMN role_position VARCHAR(20) NOT NULL DEFAULT '' COMMENT '角色定位：主角/核心角色/配角/背景群像' AFTER category",
    "SELECT 'app_character_template.role_position already exists'"
);
PREPARE character_template_role_position_stmt FROM @character_template_role_position_sql;
EXECUTE character_template_role_position_stmt;
DEALLOCATE PREPARE character_template_role_position_stmt;

SET @character_template_role_functions_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_character_template'
      AND column_name = 'role_functions'
);
SET @character_template_role_functions_sql := IF(
    @character_template_role_functions_exists = 0,
    "ALTER TABLE app_character_template ADD COLUMN role_functions TEXT NOT NULL COMMENT '角色功能标签 JSON' AFTER role_position",
    "SELECT 'app_character_template.role_functions already exists'"
);
PREPARE character_template_role_functions_stmt FROM @character_template_role_functions_sql;
EXECUTE character_template_role_functions_stmt;
DEALLOCATE PREPARE character_template_role_functions_stmt;

SET @character_template_lead_candidate_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_character_template'
      AND column_name = 'lead_candidate'
);
SET @character_template_lead_candidate_sql := IF(
    @character_template_lead_candidate_exists = 0,
    "ALTER TABLE app_character_template ADD COLUMN lead_candidate TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否可作主角候选' AFTER role_functions",
    "SELECT 'app_character_template.lead_candidate already exists'"
);
PREPARE character_template_lead_candidate_stmt FROM @character_template_lead_candidate_sql;
EXECUTE character_template_lead_candidate_stmt;
DEALLOCATE PREPARE character_template_lead_candidate_stmt;

-- 旧分类映射：主角→主角/可作主角；女主→核心角色+女主标签；反派→核心角色+反派标签；配角→配角；其他→背景群像。
UPDATE app_character_template
SET role_position = CASE category
        WHEN '主角' THEN '主角'
        WHEN '女主' THEN '核心角色'
        WHEN '反派' THEN '核心角色'
        WHEN '配角' THEN '配角'
        ELSE '背景群像'
    END,
    role_functions = CASE category
        WHEN '女主' THEN '["女主"]'
        WHEN '反派' THEN '["反派·对手"]'
        WHEN '其他' THEN '["其他"]'
        ELSE '[]'
    END,
    lead_candidate = CASE category WHEN '主角' THEN 1 ELSE 0 END
WHERE role_position = '';

ALTER TABLE app_character_template MODIFY COLUMN role_position VARCHAR(20) NOT NULL DEFAULT '配角'
    COMMENT '角色定位：主角/核心角色/配角/背景群像';
