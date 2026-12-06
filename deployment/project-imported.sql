-- 小说项目「导入来源」标记；可重复执行。
-- ⚠️ 顺序：先执行本文件，再部署/重启新代码——新代码会 SELECT 这一列，缺列会让项目读取 500。
-- 执行：sudo mysql --default-character-set=utf8mb4 AI_TEXT < deployment/project-imported.sql
-- 验证：SHOW COLUMNS FROM novel_project LIKE 'imported_from';  应返回 1 行

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_project'
      AND COLUMN_NAME = 'imported_from') = 0,
  'ALTER TABLE novel_project ADD COLUMN imported_from VARCHAR(260) NOT NULL DEFAULT '''' COMMENT ''从 txt 导入时的原文件名；空表示自建作品'' AFTER author',
  'SELECT 1');
PREPARE s FROM @sql;
EXECUTE s;
DEALLOCATE PREPARE s;
-- 老数据：已经导入但没有世界观的书，补一个占位世界观，否则续写/润色/规划会被前端锁住。
-- 只处理 imported_from 非空且确实没有世界观的项目，自建作品不受影响。
INSERT INTO novel_world (project_id, version_no, title, summary, era, rules, cultures, is_current)
SELECT p.id, 1, CONCAT(p.title, ' · 导入'),
       LEFT(COALESCE(NULLIF(p.premise, ''), '由 TXT 导入的正文'), 1000),
       LEFT(COALESCE(p.setting, ''), 500), '', '', 1
FROM novel_project p
WHERE p.imported_from <> ''
  AND NOT EXISTS (SELECT 1 FROM novel_world w WHERE w.project_id = p.id);