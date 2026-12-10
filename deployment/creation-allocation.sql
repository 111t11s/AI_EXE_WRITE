-- 创作工作台 P5：剧情分配方案（每卷目标/冲突/高潮/角色弧线/势力推进）。
ALTER TABLE app_creation_plan
    ADD COLUMN allocation LONGTEXT NULL COMMENT '剧情分配方案 JSON'
    AFTER world_seed;
