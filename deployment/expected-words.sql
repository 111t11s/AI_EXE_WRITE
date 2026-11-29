-- 全书预期字数；数据库管理员执行一次。
ALTER TABLE novel_project
    ADD COLUMN target_word_count INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '全书预期字数';
