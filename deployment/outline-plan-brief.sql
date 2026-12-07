-- 大纲分卷增加「规划简报」字段（P1/P2 规划流程的确认结果）。
-- 生产环境通常由 DBA 执行；只需执行一次。
ALTER TABLE novel_outline_volume
    ADD COLUMN plan_brief JSON NULL COMMENT '本卷规划简报（方向/骨架/必含事件/角色与势力需求）'
    AFTER plot_progression;
