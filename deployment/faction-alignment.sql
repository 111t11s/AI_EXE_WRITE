-- 势力立场与行事方式：novel_faction 与 app_faction_template 各新增两列。
-- 可重复执行：列已存在时跳过。
SET @novel_faction_alignment_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'novel_faction'
      AND column_name = 'alignment'
);
SET @novel_faction_alignment_sql := IF(
    @novel_faction_alignment_exists = 0,
    "ALTER TABLE novel_faction ADD COLUMN alignment VARCHAR(20) NOT NULL DEFAULT '' COMMENT '势力立场：绝对正义/结果正义/中立/利己之恶/绝对邪恶' AFTER faction_type",
    "SELECT 'novel_faction.alignment already exists'"
);
PREPARE novel_faction_alignment_stmt FROM @novel_faction_alignment_sql;
EXECUTE novel_faction_alignment_stmt;
DEALLOCATE PREPARE novel_faction_alignment_stmt;

SET @novel_faction_behavior_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'novel_faction'
      AND column_name = 'behavior'
);
SET @novel_faction_behavior_sql := IF(
    @novel_faction_behavior_exists = 0,
    "ALTER TABLE novel_faction ADD COLUMN behavior VARCHAR(16) NOT NULL DEFAULT '' COMMENT '行事方式：守序/务实/混乱' AFTER alignment",
    "SELECT 'novel_faction.behavior already exists'"
);
PREPARE novel_faction_behavior_stmt FROM @novel_faction_behavior_sql;
EXECUTE novel_faction_behavior_stmt;
DEALLOCATE PREPARE novel_faction_behavior_stmt;

SET @faction_template_alignment_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_faction_template'
      AND column_name = 'alignment'
);
SET @faction_template_alignment_sql := IF(
    @faction_template_alignment_exists = 0,
    "ALTER TABLE app_faction_template ADD COLUMN alignment VARCHAR(20) NOT NULL DEFAULT '' COMMENT '势力立场：绝对正义/结果正义/中立/利己之恶/绝对邪恶' AFTER faction_type",
    "SELECT 'app_faction_template.alignment already exists'"
);
PREPARE faction_template_alignment_stmt FROM @faction_template_alignment_sql;
EXECUTE faction_template_alignment_stmt;
DEALLOCATE PREPARE faction_template_alignment_stmt;

SET @faction_template_behavior_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_faction_template'
      AND column_name = 'behavior'
);
SET @faction_template_behavior_sql := IF(
    @faction_template_behavior_exists = 0,
    "ALTER TABLE app_faction_template ADD COLUMN behavior VARCHAR(16) NOT NULL DEFAULT '' COMMENT '行事方式：守序/务实/混乱' AFTER alignment",
    "SELECT 'app_faction_template.behavior already exists'"
);
PREPARE faction_template_behavior_stmt FROM @faction_template_behavior_sql;
EXECUTE faction_template_behavior_stmt;
DEALLOCATE PREPARE faction_template_behavior_stmt;
