-- 章节「章首引子 / 章末钩子」形态字段；可重复执行。
-- 规划阶段填 opening_type/hook_type/hook_strength，写作照着写，符合度核对与全书体检按它检查。
-- ⚠️ 顺序：先执行本文件，再部署/重启新代码——新代码会 SELECT 这三列，缺列会让章节读取 500。
-- 执行：sudo mysql --default-character-set=utf8mb4 AI_TEXT < deployment/chapter-plan-shape.sql
-- 验证：SHOW COLUMNS FROM novel_chapter LIKE '%hook%';  应返回 2 行（hook_type、hook_strength），
--       再执行 SHOW COLUMNS FROM novel_chapter LIKE 'opening_type';  应返回 1 行

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_chapter'
      AND COLUMN_NAME = 'opening_type') = 0,
  'ALTER TABLE novel_chapter ADD COLUMN opening_type VARCHAR(32) NOT NULL DEFAULT '''' COMMENT ''章首引子类型（规划填）'' AFTER actual_summary',
  'SELECT 1');
PREPARE s FROM @sql;
EXECUTE s;
DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_chapter'
      AND COLUMN_NAME = 'hook_type') = 0,
  'ALTER TABLE novel_chapter ADD COLUMN hook_type VARCHAR(32) NOT NULL DEFAULT '''' COMMENT ''章末钩子类型（规划填）'' AFTER opening_type',
  'SELECT 1');
PREPARE s FROM @sql;
EXECUTE s;
DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_chapter'
      AND COLUMN_NAME = 'hook_strength') = 0,
  'ALTER TABLE novel_chapter ADD COLUMN hook_strength INT UNSIGNED NOT NULL DEFAULT 0 COMMENT ''钩子强度 1-5，0 表示未标注'' AFTER hook_type',
  'SELECT 1');
PREPARE s FROM @sql;
EXECUTE s;
DEALLOCATE PREPARE s;
