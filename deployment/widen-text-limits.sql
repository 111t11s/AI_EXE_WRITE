-- 放宽 AI 生成长文本字段的上限（可重复执行）。
-- 背景：模型生成的角色/势力档案或任务错误信息偶尔超过旧列宽，触发 1406 字段值超出范围。
-- 验证：SHOW COLUMNS FROM novel_character LIKE 'appearance'; 应显示 varchar(4000)
ALTER TABLE app_generation_job MODIFY COLUMN message VARCHAR(2000) NOT NULL DEFAULT '' COMMENT '最近一条进度说明';
ALTER TABLE novel_character MODIFY COLUMN summary TEXT NOT NULL COMMENT '角色简介';
ALTER TABLE novel_character MODIFY COLUMN personality LONGTEXT NOT NULL COMMENT '性格特征与行为倾向说明';
ALTER TABLE novel_character MODIFY COLUMN background LONGTEXT NOT NULL COMMENT '角色背景经历';
ALTER TABLE novel_character MODIFY COLUMN goal TEXT NOT NULL COMMENT '角色目标';
ALTER TABLE novel_character MODIFY COLUMN motivation TEXT NOT NULL COMMENT '行动动机';
ALTER TABLE novel_character MODIFY COLUMN weakness TEXT NOT NULL COMMENT '角色弱点';
ALTER TABLE novel_character MODIFY COLUMN character_arc TEXT NOT NULL COMMENT '角色成长弧线';
ALTER TABLE novel_character MODIFY COLUMN abilities LONGTEXT NOT NULL COMMENT '角色能力与技能说明';
ALTER TABLE novel_character MODIFY COLUMN role VARCHAR(160) NOT NULL COMMENT '角色定位';
ALTER TABLE novel_character MODIFY COLUMN age VARCHAR(80) NOT NULL DEFAULT '' COMMENT '年龄或年龄段';
ALTER TABLE novel_character MODIFY COLUMN arc_stage VARCHAR(100) NOT NULL DEFAULT '' COMMENT '当前处于成长弧线哪一步';
ALTER TABLE novel_character MODIFY COLUMN appearance VARCHAR(4000) NOT NULL DEFAULT '' COMMENT '外貌与辨识特征';
ALTER TABLE novel_character MODIFY COLUMN speech_style VARCHAR(2000) NOT NULL DEFAULT '' COMMENT '说话方式与口头禅';
ALTER TABLE novel_faction MODIFY COLUMN summary TEXT NOT NULL COMMENT '势力简介';
ALTER TABLE novel_faction MODIFY COLUMN faction_type VARCHAR(200) NOT NULL DEFAULT '' COMMENT '势力类型';
ALTER TABLE novel_faction MODIFY COLUMN territory VARCHAR(1000) NOT NULL DEFAULT '' COMMENT '势力领地';
ALTER TABLE novel_faction MODIFY COLUMN leader VARCHAR(300) NOT NULL DEFAULT '' COMMENT '势力领袖';
ALTER TABLE novel_faction MODIFY COLUMN goal TEXT NOT NULL COMMENT '势力目标';
ALTER TABLE novel_character_relationship MODIFY COLUMN relationship_type VARCHAR(200) NOT NULL COMMENT '关系类型';
