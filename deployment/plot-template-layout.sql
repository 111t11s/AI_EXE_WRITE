-- 剧情模板库：保存冲突构造、出场势力、出场人数与剧情使用建议。
-- 可重复执行：列已存在时跳过。
SET @plot_template_conflict_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_plot_template'
      AND column_name = 'conflict_construction'
);
SET @plot_template_conflict_sql := IF(
    @plot_template_conflict_exists = 0,
    "ALTER TABLE app_plot_template ADD COLUMN conflict_construction TEXT NOT NULL COMMENT '冲突构造' AFTER connections",
    "SELECT 'conflict_construction already exists'"
);
PREPARE plot_template_conflict_stmt FROM @plot_template_conflict_sql;
EXECUTE plot_template_conflict_stmt;
DEALLOCATE PREPARE plot_template_conflict_stmt;

SET @plot_template_factions_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_plot_template'
      AND column_name = 'faction_analysis'
);
SET @plot_template_factions_sql := IF(
    @plot_template_factions_exists = 0,
    "ALTER TABLE app_plot_template ADD COLUMN faction_analysis LONGTEXT NOT NULL COMMENT '出场势力 JSON' AFTER conflict_construction",
    "SELECT 'faction_analysis already exists'"
);
PREPARE plot_template_factions_stmt FROM @plot_template_factions_sql;
EXECUTE plot_template_factions_stmt;
DEALLOCATE PREPARE plot_template_factions_stmt;

SET @plot_template_cast_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_plot_template'
      AND column_name = 'cast_analysis'
);
SET @plot_template_cast_sql := IF(
    @plot_template_cast_exists = 0,
    "ALTER TABLE app_plot_template ADD COLUMN cast_analysis LONGTEXT NOT NULL COMMENT '出场人数与角色分工 JSON' AFTER faction_analysis",
    "SELECT 'cast_analysis already exists'"
);
PREPARE plot_template_cast_stmt FROM @plot_template_cast_sql;
EXECUTE plot_template_cast_stmt;
DEALLOCATE PREPARE plot_template_cast_stmt;

SET @plot_template_usage_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_plot_template'
      AND column_name = 'usage_advice'
);
SET @plot_template_usage_sql := IF(
    @plot_template_usage_exists = 0,
    "ALTER TABLE app_plot_template ADD COLUMN usage_advice TEXT NOT NULL COMMENT '剧情使用建议' AFTER cast_analysis",
    "SELECT 'usage_advice already exists'"
);
PREPARE plot_template_usage_stmt FROM @plot_template_usage_sql;
EXECUTE plot_template_usage_stmt;
DEALLOCATE PREPARE plot_template_usage_stmt;
