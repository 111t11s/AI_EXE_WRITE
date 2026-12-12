-- 剧情规划：节点阶段、目标字数、下一卷伏笔。
SET @plot_node_phase := (SELECT COUNT(*) FROM information_schema.columns
  WHERE table_schema=DATABASE() AND table_name='novel_plot_beat' AND column_name='phase');
SET @sql1 := IF(@plot_node_phase=0,
  "ALTER TABLE novel_plot_beat ADD COLUMN phase VARCHAR(20) NOT NULL DEFAULT '过渡' COMMENT '起始/过渡/高潮/结尾' AFTER foreshadowing",
  "SELECT 'phase exists'");
PREPARE s1 FROM @sql1; EXECUTE s1; DEALLOCATE PREPARE s1;
SET @plot_node_words := (SELECT COUNT(*) FROM information_schema.columns
  WHERE table_schema=DATABASE() AND table_name='novel_plot_beat' AND column_name='target_words');
SET @sql2 := IF(@plot_node_words=0,
  "ALTER TABLE novel_plot_beat ADD COLUMN target_words INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '本节点预估字数' AFTER phase",
  "SELECT 'target_words exists'");
PREPARE s2 FROM @sql2; EXECUTE s2; DEALLOCATE PREPARE s2;
SET @plot_node_next := (SELECT COUNT(*) FROM information_schema.columns
  WHERE table_schema=DATABASE() AND table_name='novel_plot_beat' AND column_name='next_volume_foreshadow');
SET @sql3 := IF(@plot_node_next=0,
  "ALTER TABLE novel_plot_beat ADD COLUMN next_volume_foreshadow TEXT NULL COMMENT '为下一卷埋设的伏笔' AFTER target_words",
  "SELECT 'next_volume_foreshadow exists'");
PREPARE s3 FROM @sql3; EXECUTE s3; DEALLOCATE PREPARE s3;
