-- 分卷字数比例：全书总字数按 343/352/3223 等权重切到各卷。
-- 老库执行一次；新库由 db/schema.sql 直接创建。
ALTER TABLE novel_project
    ADD COLUMN volume_ratio VARCHAR(20) NOT NULL DEFAULT ''
    COMMENT '分卷字数权重串，如343/352/3223'
    AFTER target_word_count;
