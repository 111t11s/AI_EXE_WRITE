-- 章节「正文检查状态」字段；可重复执行。
-- 记录初稿生成后的有效字数区间、自校验差异、审读报告与符合度报告，供审读/体检复用。
-- ⚠️ 顺序：先执行本文件，再部署/重启新代码——新代码会 SELECT 这一列，缺列会让章节读取 500。
-- 执行：sudo mysql --default-character-set=utf8mb4 AI_TEXT < deployment/chapter-check-state.sql
-- 验证：SHOW COLUMNS FROM novel_chapter LIKE 'check_state';  应返回 1 行

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_chapter'
      AND COLUMN_NAME = 'check_state') = 0,
  'ALTER TABLE novel_chapter ADD COLUMN check_state JSON NULL COMMENT ''正文生成后的检查状态（word_range/self_check/review/conformance）'' AFTER fact_conflicts',
  'SELECT 1');
PREPARE s FROM @sql;
EXECUTE s;
DEALLOCATE PREPARE s;
