-- 剧情模板库：增加剧情线程与篇章结构化字段。
-- 可重复执行：列已存在时跳过。
SET @plot_template_threads_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_plot_template'
      AND column_name = 'story_threads'
);
SET @plot_template_threads_sql := IF(
    @plot_template_threads_exists = 0,
    "ALTER TABLE app_plot_template ADD COLUMN story_threads LONGTEXT NOT NULL COMMENT '剧情线程 JSON' AFTER nodes",
    "SELECT 'story_threads already exists'"
);
PREPARE plot_template_threads_stmt FROM @plot_template_threads_sql;
EXECUTE plot_template_threads_stmt;
DEALLOCATE PREPARE plot_template_threads_stmt;

SET @plot_template_arcs_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_plot_template'
      AND column_name = 'arcs'
);
SET @plot_template_arcs_sql := IF(
    @plot_template_arcs_exists = 0,
    "ALTER TABLE app_plot_template ADD COLUMN arcs LONGTEXT NOT NULL COMMENT '剧情篇章 JSON' AFTER story_threads",
    "SELECT 'arcs already exists'"
);
PREPARE plot_template_arcs_stmt FROM @plot_template_arcs_sql;
EXECUTE plot_template_arcs_stmt;
DEALLOCATE PREPARE plot_template_arcs_stmt;

SET @plot_template_promise_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_plot_template'
      AND column_name = 'promise'
);
SET @plot_template_promise_sql := IF(
    @plot_template_promise_exists = 0,
    "ALTER TABLE app_plot_template ADD COLUMN promise LONGTEXT NOT NULL COMMENT '读者承诺 JSON' AFTER arcs",
    "SELECT 'promise already exists'"
);
PREPARE plot_template_promise_stmt FROM @plot_template_promise_sql;
EXECUTE plot_template_promise_stmt;
DEALLOCATE PREPARE plot_template_promise_stmt;
