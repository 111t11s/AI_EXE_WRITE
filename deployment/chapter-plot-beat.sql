-- 章节规划绑定剧情节点。
SET @chapter_plot_beat := (SELECT COUNT(*) FROM information_schema.columns
  WHERE table_schema=DATABASE() AND table_name='novel_chapter' AND column_name='plot_beat_id');
SET @sql := IF(@chapter_plot_beat=0,
  "ALTER TABLE novel_chapter ADD COLUMN plot_beat_id BIGINT UNSIGNED NULL COMMENT '绑定的剧情节点 ID' AFTER volume_id",
  "SELECT 'plot_beat_id exists'");
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;
SET @chapter_plot_fk := (SELECT COUNT(*) FROM information_schema.table_constraints
  WHERE table_schema=DATABASE() AND table_name='novel_chapter' AND constraint_name='fk_chapter_plot_beat');
SET @sql2 := IF(@chapter_plot_fk=0,
  "ALTER TABLE novel_chapter ADD CONSTRAINT fk_chapter_plot_beat FOREIGN KEY (plot_beat_id) REFERENCES novel_plot_beat(id) ON DELETE SET NULL",
  "SELECT 'fk_chapter_plot_beat exists'");
PREPARE stmt2 FROM @sql2; EXECUTE stmt2; DEALLOCATE PREPARE stmt2;
