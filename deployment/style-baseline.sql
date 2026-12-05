-- 小说项目「全书文风基准」字段；可重复执行。
-- 存文风指纹、2 段基准段落、负面清单，以及第 1 章定稿后回填的校准段落。
-- ⚠️ 顺序：先执行本文件，再部署/重启新代码——新代码会 SELECT 这一列，缺列会导致项目读取 500。
-- 执行：sudo mysql --default-character-set=utf8mb4 AI_TEXT < deployment/style-baseline.sql
-- 验证：SHOW COLUMNS FROM novel_project LIKE 'style_baseline';  应返回 1 行

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_project'
      AND COLUMN_NAME = 'style_baseline') = 0,
  'ALTER TABLE novel_project ADD COLUMN style_baseline JSON NULL COMMENT ''全书文风基准：指纹/基准段落/负面清单/第1章校准段落'' AFTER is_public',
  'SELECT 1');
PREPARE s FROM @sql;
EXECUTE s;
DEALLOCATE PREPARE s;
