-- 创作链数据库自检：present=1 表示已就绪，present=0 表示还需执行对应 SQL。
SELECT '角色模板·共享' AS feature, 'app_character_template' AS table_name, 'is_shared' AS object_name,
       (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE()
        AND table_name='app_character_template' AND column_name='is_shared') AS present
UNION ALL
SELECT '角色模板·分析思路', 'app_character_template', 'analysis',
       (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE()
        AND table_name='app_character_template' AND column_name='analysis')
UNION ALL
SELECT '角色模板·分类', 'app_character_template', 'category',
       (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE()
        AND table_name='app_character_template' AND column_name='category')
UNION ALL
SELECT '剧情模板·表', 'app_plot_template', 'table',
       (SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE()
        AND table_name='app_plot_template')
UNION ALL
SELECT '剧情模板·分类', 'app_plot_template', 'template_type',
       (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE()
        AND table_name='app_plot_template' AND column_name='template_type')
UNION ALL
SELECT '世界观模板·表', 'app_world_template', 'table',
       (SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE()
        AND table_name='app_world_template')
UNION ALL
SELECT '势力模板·表', 'app_faction_template', 'table',
       (SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE()
        AND table_name='app_faction_template')
UNION ALL
SELECT '创作计划·模板引用', 'app_creation_plan', 'template_refs',
       (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE()
        AND table_name='app_creation_plan' AND column_name='template_refs')
UNION ALL
SELECT '创作计划·新建阶段构造', 'app_creation_plan', 'stage_constructs',
       (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE()
        AND table_name='app_creation_plan' AND column_name='stage_constructs')
UNION ALL
SELECT '剧情节点·阶段/字数/下一卷伏笔', 'novel_plot_beat', 'phase',
       (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE()
        AND table_name='novel_plot_beat' AND column_name='phase')
UNION ALL
SELECT '剧情节点·目标字数', 'novel_plot_beat', 'target_words',
       (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE()
        AND table_name='novel_plot_beat' AND column_name='target_words')
UNION ALL
SELECT '剧情节点·下一卷伏笔', 'novel_plot_beat', 'next_volume_foreshadow',
       (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE()
        AND table_name='novel_plot_beat' AND column_name='next_volume_foreshadow')
UNION ALL
SELECT '章节·绑定剧情节点', 'novel_chapter', 'plot_beat_id',
       (SELECT COUNT(*) FROM information_schema.columns WHERE table_schema=DATABASE()
        AND table_name='novel_chapter' AND column_name='plot_beat_id');
