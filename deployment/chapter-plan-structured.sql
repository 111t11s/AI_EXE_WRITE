-- 章节结构化规划：一句话大纲、章节契约、出场角色与场景；可重复执行。
-- 先执行本文件，再部署新代码。

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_chapter'
      AND COLUMN_NAME = 'plan') = 0,
  'ALTER TABLE novel_chapter ADD COLUMN plan JSON NULL COMMENT ''章节结构化规划：theme/contract/cast/scenes'' AFTER summary',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;
