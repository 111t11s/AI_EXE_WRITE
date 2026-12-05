-- 技法反馈闭环字段；可重复执行。
-- ① novel_chapter.technique_ids：本章注入过的技法 ID，审读时据此判断是否落地
-- ② app_analysis_technique.injected_count / adopted_count：累计注入与落地次数，用于排序降权
-- ⚠️ 顺序：先执行本文件，再部署/重启新代码——新代码会 SELECT 这些列，缺列会让章节读取 500。
-- 执行：sudo mysql --default-character-set=utf8mb4 AI_TEXT < deployment/technique-feedback.sql
-- 验证：SHOW COLUMNS FROM novel_chapter LIKE 'technique_ids';            应 1 行
--       SHOW COLUMNS FROM app_analysis_technique LIKE '%_count';        应 2 行

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_chapter'
      AND COLUMN_NAME = 'technique_ids') = 0,
  'ALTER TABLE novel_chapter ADD COLUMN technique_ids JSON NULL COMMENT ''本章注入的参考技法 ID 列表'' AFTER hook_strength',
  'SELECT 1');
PREPARE s FROM @sql;
EXECUTE s;
DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'app_analysis_technique'
      AND COLUMN_NAME = 'injected_count') = 0,
  'ALTER TABLE app_analysis_technique ADD COLUMN injected_count INT UNSIGNED NOT NULL DEFAULT 0 COMMENT ''被注入到正文的次数'' AFTER source',
  'SELECT 1');
PREPARE s FROM @sql;
EXECUTE s;
DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'app_analysis_technique'
      AND COLUMN_NAME = 'adopted_count') = 0,
  'ALTER TABLE app_analysis_technique ADD COLUMN adopted_count INT UNSIGNED NOT NULL DEFAULT 0 COMMENT ''审读判定为已落地的次数'' AFTER injected_count',
  'SELECT 1');
PREPARE s FROM @sql;
EXECUTE s;
DEALLOCATE PREPARE s;
