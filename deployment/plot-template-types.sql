-- 剧情模板：公共模板分类。
SET @plot_type_exists := (
  SELECT COUNT(*) FROM information_schema.columns
  WHERE table_schema = DATABASE() AND table_name = 'app_plot_template' AND column_name = 'template_type'
);
SET @plot_type_sql := IF(@plot_type_exists = 0,
  "ALTER TABLE app_plot_template ADD COLUMN template_type VARCHAR(20) NOT NULL DEFAULT '完整剧情' COMMENT '完整剧情/开头模板/过渡模板/副本探索模板' AFTER genre",
  "SELECT 'template_type already exists'");
PREPARE plot_type_stmt FROM @plot_type_sql;
EXECUTE plot_type_stmt;
DEALLOCATE PREPARE plot_type_stmt;
