-- 分卷「章节规划区间」字段；可重复执行。
-- ⚠️ 顺序：先执行本文件，再部署/重启新代码——新代码会 SELECT 这两列，缺列会导致分卷读取 500。
-- 记录本卷规划覆盖的章号范围，用来判断缺号（含末尾没规划成功的章节）。
-- 执行：sudo mysql --default-character-set=utf8mb4 AI_TEXT < deployment/chapter-plan-range.sql
-- 验证：SHOW COLUMNS FROM novel_outline_volume LIKE 'planned_chapter_%';  应返回 2 行

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_outline_volume'
      AND COLUMN_NAME = 'planned_chapter_start') = 0,
  'ALTER TABLE novel_outline_volume ADD COLUMN planned_chapter_start INT UNSIGNED NULL COMMENT ''本卷章节规划起始章号'' AFTER plot_progression',
  'SELECT 1');
PREPARE s FROM @sql;
EXECUTE s;
DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_outline_volume'
      AND COLUMN_NAME = 'planned_chapter_end') = 0,
  'ALTER TABLE novel_outline_volume ADD COLUMN planned_chapter_end INT UNSIGNED NULL COMMENT ''本卷章节规划结束章号'' AFTER planned_chapter_start',
  'SELECT 1');
PREPARE s FROM @sql;
EXECUTE s;
DEALLOCATE PREPARE s;
