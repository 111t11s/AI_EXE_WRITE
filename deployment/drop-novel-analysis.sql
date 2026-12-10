-- 可选：彻底删除已下线的小说拆解/写作技法表（会永久丢失历史拆解与技法数据）。
-- 执行前务必备份；只在确认不再需要旧拆解报告时运行。
DROP TABLE IF EXISTS app_analysis_technique;
DROP TABLE IF EXISTS app_analysis_candidate;
DROP TABLE IF EXISTS app_analysis_dimension;
DROP TABLE IF EXISTS app_novel_analysis;
ALTER TABLE novel_chapter DROP COLUMN technique_ids;
