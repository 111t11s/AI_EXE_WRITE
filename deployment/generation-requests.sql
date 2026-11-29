-- 生成任务保存原始请求，失败后可恢复填写并重试；数据库管理员执行一次。
ALTER TABLE app_generation_job
    ADD COLUMN request LONGTEXT NULL AFTER truncated;
