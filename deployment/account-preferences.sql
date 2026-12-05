-- 账号「创作偏好」字段；可重复执行。
-- 存手动设置的题材/风格/基调/篇幅/不喜欢的元素/常用章数；历史作品归纳的部分不落库，读取时合并。
-- ⚠️ 顺序：先执行本文件，再部署/重启新代码——新代码会 SELECT 这一列，缺列会让登录/账号信息读取 500。
-- 执行：sudo mysql --default-character-set=utf8mb4 AI_TEXT < deployment/account-preferences.sql
-- 验证：SHOW COLUMNS FROM app_account LIKE 'preferences';  应返回 1 行

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'app_account'
      AND COLUMN_NAME = 'preferences') = 0,
  'ALTER TABLE app_account ADD COLUMN preferences JSON NULL COMMENT ''创作偏好：题材/风格/基调/篇幅/不喜欢的元素/常用章数'' AFTER is_admin',
  'SELECT 1');
PREPARE s FROM @sql;
EXECUTE s;
DEALLOCATE PREPARE s;
