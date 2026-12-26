-- 伏笔分级与杂记卷级/全局范围；可重复执行。
-- 先执行本文件，再部署新代码。
-- 伏笔 level: short/volume/book；杂记 scope: volume/global。

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_foreshadow'
      AND COLUMN_NAME = 'level') = 0,
  'ALTER TABLE novel_foreshadow ADD COLUMN level VARCHAR(16) NOT NULL DEFAULT ''book'' COMMENT ''short/volume/book'' AFTER category',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_foreshadow'
      AND COLUMN_NAME = 'target_volume_id') = 0,
  'ALTER TABLE novel_foreshadow ADD COLUMN target_volume_id BIGINT UNSIGNED NULL COMMENT ''卷级伏笔的目标卷'' AFTER level',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.STATISTICS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_foreshadow'
      AND INDEX_NAME = 'idx_foreshadow_project_level') = 0,
  'ALTER TABLE novel_foreshadow ADD KEY idx_foreshadow_project_level (project_id, level)',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.TABLE_CONSTRAINTS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_foreshadow'
      AND CONSTRAINT_NAME = 'fk_foreshadow_target_volume') = 0,
  'ALTER TABLE novel_foreshadow ADD CONSTRAINT fk_foreshadow_target_volume FOREIGN KEY (target_volume_id) REFERENCES novel_outline_volume(id) ON DELETE SET NULL',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_misc_note'
      AND COLUMN_NAME = 'scope') = 0,
  'ALTER TABLE novel_misc_note ADD COLUMN scope VARCHAR(16) NOT NULL DEFAULT ''global'' COMMENT ''volume/global'' AFTER note_type',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_misc_note'
      AND COLUMN_NAME = 'volume_id') = 0,
  'ALTER TABLE novel_misc_note ADD COLUMN volume_id BIGINT UNSIGNED NULL COMMENT ''卷级杂记所属卷'' AFTER scope',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_misc_note'
      AND COLUMN_NAME = 'merged_global_id') = 0,
  'ALTER TABLE novel_misc_note ADD COLUMN merged_global_id BIGINT UNSIGNED NULL COMMENT ''归并后的全局杂记'' AFTER last_chapter_id',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_misc_note'
      AND COLUMN_NAME = 'merged_volume_id') = 0,
  'ALTER TABLE novel_misc_note ADD COLUMN merged_volume_id BIGINT UNSIGNED NULL COMMENT ''归并来源卷'' AFTER merged_global_id',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_misc_note'
      AND COLUMN_NAME = 'merged_at') = 0,
  'ALTER TABLE novel_misc_note ADD COLUMN merged_at DATETIME NULL COMMENT ''归并时间'' AFTER merged_volume_id',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_misc_note'
      AND COLUMN_NAME = 'manual_override') = 0,
  'ALTER TABLE novel_misc_note ADD COLUMN manual_override TINYINT(1) NOT NULL DEFAULT 0 COMMENT ''用户手工编辑保护'' AFTER merged_at',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.STATISTICS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_misc_note'
      AND INDEX_NAME = 'uk_misc_note_project_type_title') > 0,
  'ALTER TABLE novel_misc_note DROP INDEX uk_misc_note_project_type_title',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.STATISTICS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_misc_note'
      AND INDEX_NAME = 'idx_misc_note_project_scope_volume_type_title') = 0,
  'ALTER TABLE novel_misc_note ADD KEY idx_misc_note_project_scope_volume_type_title (project_id, scope, volume_id, note_type, title)',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.TABLE_CONSTRAINTS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_misc_note'
      AND CONSTRAINT_NAME = 'fk_misc_note_volume') = 0,
  'ALTER TABLE novel_misc_note ADD CONSTRAINT fk_misc_note_volume FOREIGN KEY (volume_id) REFERENCES novel_outline_volume(id) ON DELETE SET NULL',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.TABLE_CONSTRAINTS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'novel_misc_note'
      AND CONSTRAINT_NAME = 'fk_misc_note_merged_volume') = 0,
  'ALTER TABLE novel_misc_note ADD CONSTRAINT fk_misc_note_merged_volume FOREIGN KEY (merged_volume_id) REFERENCES novel_outline_volume(id) ON DELETE SET NULL',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;
