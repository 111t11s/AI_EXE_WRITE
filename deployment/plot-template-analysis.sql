-- 剧情模板库：保存伏笔揭示与剧情关联（承上启下）分析。
-- 可重复执行：列已存在时跳过。
SET @plot_template_foreshadowing_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_plot_template'
      AND column_name = 'foreshadowing'
);
SET @plot_template_foreshadowing_sql := IF(
    @plot_template_foreshadowing_exists = 0,
    "ALTER TABLE app_plot_template ADD COLUMN foreshadowing TEXT NOT NULL COMMENT '伏笔揭示' AFTER ending",
    "SELECT 'foreshadowing already exists'"
);
PREPARE plot_template_foreshadowing_stmt FROM @plot_template_foreshadowing_sql;
EXECUTE plot_template_foreshadowing_stmt;
DEALLOCATE PREPARE plot_template_foreshadowing_stmt;

SET @plot_template_connections_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_plot_template'
      AND column_name = 'connections'
);
SET @plot_template_connections_sql := IF(
    @plot_template_connections_exists = 0,
    "ALTER TABLE app_plot_template ADD COLUMN connections TEXT NOT NULL COMMENT '剧情关联（承上启下）' AFTER foreshadowing",
    "SELECT 'connections already exists'"
);
PREPARE plot_template_connections_stmt FROM @plot_template_connections_sql;
EXECUTE plot_template_connections_stmt;
DEALLOCATE PREPARE plot_template_connections_stmt;
