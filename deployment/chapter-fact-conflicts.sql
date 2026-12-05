-- 章节「事实矛盾」字段；可重复执行。
-- 事后摘要对照设定与事实词典，发现数字/时间线/物品归属对不上时写入本列，全书体检以「事实矛盾」报出。
-- ⚠️ 顺序：先执行本文件，再部署/重启新代码——新代码会 SELECT 这一列，缺列会让章节读取 500。
-- 执行：sudo mysql --default-character-set=utf8mb4 AI_TEXT < deployment/chapter-fact-conflicts.sql
-- 验证：SHOW COLUMNS FROM novel_chapter LIKE 'fact_conflicts';  应返回 1 行

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_chapter'
      AND COLUMN_NAME = 'fact_conflicts') = 0,
  'ALTER TABLE novel_chapter ADD COLUMN fact_conflicts JSON NULL COMMENT ''本章与事实词典的矛盾（name/fact_value/conflict）'' AFTER technique_ids',
  'SELECT 1');
PREPARE s FROM @sql;
EXECUTE s;
DEALLOCATE PREPARE s;
