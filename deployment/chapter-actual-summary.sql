-- 章节「事后摘要」字段；可重复执行。
-- 事后摘要记录正文实际发生了什么，下一章优先用它承接；旧数据为空时回退到章节计划摘要。
-- ⚠️ 顺序：先执行本文件，再部署/重启新代码——新代码会 SELECT 这一列，缺列会导致章节读取 500。
-- 执行：sudo mysql --default-character-set=utf8mb4 AI_TEXT < deployment/chapter-actual-summary.sql
-- 验证：SHOW COLUMNS FROM novel_chapter LIKE 'actual_summary';  应返回 1 行

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_chapter'
      AND COLUMN_NAME = 'actual_summary') = 0,
  'ALTER TABLE novel_chapter ADD COLUMN actual_summary TEXT NULL COMMENT ''正文写完后生成的事后摘要（实际发生了什么）'' AFTER summary',
  'SELECT 1');
PREPARE s FROM @sql;
EXECUTE s;
DEALLOCATE PREPARE s;
