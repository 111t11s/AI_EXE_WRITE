-- 给角色模板增加出处作品类型（东方玄幻/都市/科幻等），用于模板库筛选。
SET @has_genre := (
  SELECT COUNT(*) FROM information_schema.columns
  WHERE table_schema = DATABASE() AND table_name = 'app_character_template' AND column_name = 'genre'
);
SET @ddl := IF(@has_genre = 0,
  'ALTER TABLE app_character_template ADD COLUMN genre VARCHAR(40) NOT NULL DEFAULT '''' COMMENT ''出处作品类型'' AFTER source',
  'SELECT 1');
PREPARE stmt FROM @ddl;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;
