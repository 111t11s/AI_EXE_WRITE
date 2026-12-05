-- 小说项目作者署名；可重复执行。
-- ⚠️ 顺序：先执行本文件，再部署/重启新代码——新代码会 SELECT 这一列，缺列会让项目读取 500。
-- 执行：sudo mysql --default-character-set=utf8mb4 AI_TEXT < deployment/project-author.sql
-- 验证：SHOW COLUMNS FROM novel_project LIKE 'author';  应返回 1 行

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_project'
      AND COLUMN_NAME = 'author') = 0,
  'ALTER TABLE novel_project ADD COLUMN author VARCHAR(120) NOT NULL DEFAULT '''' COMMENT ''作者署名（导入 txt 时从文件读取）'' AFTER title',
  'SELECT 1');
PREPARE s FROM @sql;
EXECUTE s;
DEALLOCATE PREPARE s;
