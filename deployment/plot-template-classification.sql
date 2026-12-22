-- 剧情模板库：增加剧情分类与预计正文篇数。
-- 可重复执行：列已存在时跳过。
SET @plot_template_scope_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_plot_template'
      AND column_name = 'plot_scope'
);
SET @plot_template_scope_sql := IF(
    @plot_template_scope_exists = 0,
    "ALTER TABLE app_plot_template ADD COLUMN plot_scope VARCHAR(20) NOT NULL COMMENT '剧情范围：整书主线/卷级主线/阶段篇章/支线副本' AFTER genre",
    "SELECT 'plot_scope already exists'"
);
PREPARE plot_template_scope_stmt FROM @plot_template_scope_sql;
EXECUTE plot_template_scope_stmt;
DEALLOCATE PREPARE plot_template_scope_stmt;

SET @plot_template_functions_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_plot_template'
      AND column_name = 'plot_functions'
);
SET @plot_template_functions_sql := IF(
    @plot_template_functions_exists = 0,
    "ALTER TABLE app_plot_template ADD COLUMN plot_functions LONGTEXT NOT NULL COMMENT '剧情作用 JSON' AFTER plot_scope",
    "SELECT 'plot_functions already exists'"
);
PREPARE plot_template_functions_stmt FROM @plot_template_functions_sql;
EXECUTE plot_template_functions_stmt;
DEALLOCATE PREPARE plot_template_functions_stmt;

SET @plot_template_stages_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_plot_template'
      AND column_name = 'applicable_stages'
);
SET @plot_template_stages_sql := IF(
    @plot_template_stages_exists = 0,
    "ALTER TABLE app_plot_template ADD COLUMN applicable_stages LONGTEXT NOT NULL COMMENT '适用阶段 JSON' AFTER plot_functions",
    "SELECT 'applicable_stages already exists'"
);
PREPARE plot_template_stages_stmt FROM @plot_template_stages_sql;
EXECUTE plot_template_stages_stmt;
DEALLOCATE PREPARE plot_template_stages_stmt;

SET @plot_template_conflict_scale_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_plot_template'
      AND column_name = 'conflict_scale'
);
SET @plot_template_conflict_scale_sql := IF(
    @plot_template_conflict_scale_exists = 0,
    "ALTER TABLE app_plot_template ADD COLUMN conflict_scale VARCHAR(20) NOT NULL COMMENT '冲突层级：个人/组织/体制/世界/规则' AFTER applicable_stages",
    "SELECT 'conflict_scale already exists'"
);
PREPARE plot_template_conflict_scale_stmt FROM @plot_template_conflict_scale_sql;
EXECUTE plot_template_conflict_scale_stmt;
DEALLOCATE PREPARE plot_template_conflict_scale_stmt;

SET @plot_template_words_min_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_plot_template'
      AND column_name = 'expected_words_min'
);
SET @plot_template_words_min_sql := IF(
    @plot_template_words_min_exists = 0,
    "ALTER TABLE app_plot_template ADD COLUMN expected_words_min INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '预计正文最少字数' AFTER conflict_scale",
    "SELECT 'expected_words_min already exists'"
);
PREPARE plot_template_words_min_stmt FROM @plot_template_words_min_sql;
EXECUTE plot_template_words_min_stmt;
DEALLOCATE PREPARE plot_template_words_min_stmt;

SET @plot_template_words_max_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_plot_template'
      AND column_name = 'expected_words_max'
);
SET @plot_template_words_max_sql := IF(
    @plot_template_words_max_exists = 0,
    "ALTER TABLE app_plot_template ADD COLUMN expected_words_max INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '预计正文最多字数' AFTER expected_words_min",
    "SELECT 'expected_words_max already exists'"
);
PREPARE plot_template_words_max_stmt FROM @plot_template_words_max_sql;
EXECUTE plot_template_words_max_stmt;
DEALLOCATE PREPARE plot_template_words_max_stmt;

SET @plot_template_words_basis_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_plot_template'
      AND column_name = 'expected_words_basis'
);
SET @plot_template_words_basis_sql := IF(
    @plot_template_words_basis_exists = 0,
    "ALTER TABLE app_plot_template ADD COLUMN expected_words_basis TEXT NOT NULL COMMENT '预计字数估算依据' AFTER expected_words_max",
    "SELECT 'expected_words_basis already exists'"
);
PREPARE plot_template_words_basis_stmt FROM @plot_template_words_basis_sql;
EXECUTE plot_template_words_basis_stmt;
DEALLOCATE PREPARE plot_template_words_basis_stmt;
