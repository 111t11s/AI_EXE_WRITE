-- 数据库结构体检（只读，SELECT only，不改任何数据、不需要写权限）
--
-- 用法（在服务器上，数据库账号需能读 information_schema）：
--   mysql -u <用户> -p <数据库名> < deployment/schema-check.sql
-- 或用应用自己的 .env 账号：
--   cd /opt/aitxt && mysql -u"$(grep ^DB_USER .env | cut -d= -f2)" -p"$(grep ^DB_PASSWORD .env | cut -d= -f2)" \
--     "$(grep ^DB_NAME .env | cut -d= -f2)" < deployment/schema-check.sql
--
-- 期望结果：两条查询都返回空结果集（Empty set）。
-- 若返回行，说明该表/列缺失，按下面的对照补迁移：
--
--   表/列                                    补法
--   novel_project.target_word_count          python -m db.migrate_expected_words（服务启动也会自动补）/ deployment/expected-words.sql
--   novel_project.is_public                  python -m db.migrate_public_library
--   novel_project.deleted_at / purge_at      python -m db.migrate_project_trash
--   app_account.is_admin                     python -m db.migrate_admin / deployment/admin-role.sql
--   novel_world.template                     python -m db.migrate_world_template / deployment/world-template.sql
--   novel_outline_volume 的 5 个规划列        python -m db.migrate_foreshadow_planning / deployment/foreshadow-planning.sql
--   novel_outline_volume 的章节规划区间列      python -m db.migrate_chapter_plan_range / deployment/chapter-plan-range.sql
--   app_generation_job.request               python -m db.migrate_generation_requests / deployment/generation-requests.sql
--   app_account / app_auth_session           python -m db.migrate_accounts（老库首次升级必跑）
--   app_generation_job                       python -m db.migrate_generation_jobs / deployment/generation-jobs.sql
--   app_document_topic                       python -m db.migrate_document_topics / deployment/document-topics.sql
--   app_setting_expansion                    python -m db.migrate_setting_expansion / deployment/setting-expansion.sql
--   app_entity_review                        python -m db.migrate_entity_reviews / deployment/entity-reviews.sql
--   app_consistency_approval                 python -m db.migrate_consistency_approvals / deployment/consistency-approvals.sql
--   app_consistency_issue                    python -m db.migrate_consistency_issues / deployment/consistency-issues.sql
--   novel_foreshadow / novel_misc_note       python -m db.migrate_story_notes / deployment/story-notes.sql
--   novel_foreshadow_chapter                 python -m db.migrate_foreshadow_chapters / deployment/foreshadow-chapters.sql
--   novel_character_progress                 python -m db.migrate_character_progress / deployment/character-progress.sql
--   novel_canon_assertion（整表）              python -m db.migrate_canon_ledger / deployment/canon-ledger.sql
--   novel_book_plan（整表）                    python -m db.migrate_book_plan / deployment/book-plan.sql
--   novel_character_relationship             python -m db.migrate_character_relationships / deployment/character-relationships.sql
--   app_account.preferences                   python -m db.migrate_account_preferences / deployment/account-preferences.sql
--   app_account.default_model                 python -m db.migrate_account_default_model / deployment/account-default-model.sql
--   novel_faction / app_faction_template 立场与行事方式  python -m db.migrate_faction_alignment / deployment/faction-alignment.sql
--   app_health_snapshot（整表）                 python -m db.migrate_health_snapshots / deployment/health-snapshots.sql
--   novel_fact（整表）                         python -m db.migrate_novel_facts / deployment/novel-fact.sql
--   novel_project.style_baseline              python -m db.migrate_style_baseline / deployment/style-baseline.sql
--   novel_chapter.actual_summary              python -m db.migrate_chapter_actual_summary / deployment/chapter-actual-summary.sql
--   novel_chapter 形态三列                     python -m db.migrate_chapter_plan_shape / deployment/chapter-plan-shape.sql
--   novel_chapter.fact_conflicts               python -m db.migrate_chapter_fact_conflicts / deployment/chapter-fact-conflicts.sql
--   novel_chapter.check_state                  python -m db.migrate_chapter_check_state / deployment/chapter-check-state.sql
--   角色策略（主角模式/人物声音/关系状态/别名表）  python -m db.migrate_character_strategy / deployment/character-strategy.sql
--   novel_project.author（TXT 导入的作者署名）       python -m db.migrate_project_author / deployment/project-author.sql
--   novel_project.imported_from（导入来源标记）     python -m db.migrate_project_imported / deployment/project-imported.sql
--   novel_chapter_character                  python -m db.migrate_chapter_cast / deployment/chapter-cast.sql
--   novel_volume_character                   python -m db.migrate_volume_characters（无独立 SQL，需临时 DDL 权限）
--   app_novel_creation_draft（整表）             python -m db.migrate_novel_creation_drafts / deployment/novel-creation-drafts.sql
--   app_character_template.charm（角色魅力）       python -m db.migrate_character_template_charm / deployment/character-template-charm.sql
--   app_character_template.factions / app_faction_template.members  python -m db.migrate_template_factions / deployment/template-factions.sql
--   app_character_template.skills（技能档案）       python -m db.migrate_character_template_skills / deployment/character-template-skills.sql
--   app_character_template 角色分类三列             python -m db.migrate_character_template_roles / deployment/character-template-roles.sql
SELECT CONCAT('缺表：', n.t) AS missing
FROM (
SELECT 'app_account' AS t
    UNION ALL
    SELECT 'app_auth_session' AS t
    UNION ALL
    SELECT 'app_generation_job' AS t
    UNION ALL
    SELECT 'app_document_topic' AS t
    UNION ALL
    SELECT 'app_setting_expansion' AS t
    UNION ALL
    SELECT 'novel_project' AS t
    UNION ALL
    SELECT 'novel_book_plan' AS t
    UNION ALL
    SELECT 'novel_design_session' AS t
    UNION ALL
    SELECT 'novel_design_message' AS t
    UNION ALL
    SELECT 'novel_world' AS t
    UNION ALL
    SELECT 'novel_region' AS t
    UNION ALL
    SELECT 'novel_power_system' AS t
    UNION ALL
    SELECT 'novel_power_rank' AS t
    UNION ALL
    SELECT 'novel_cheat_system' AS t
    UNION ALL
    SELECT 'novel_faction' AS t
    UNION ALL
    SELECT 'novel_character' AS t
    UNION ALL
    SELECT 'novel_character_relationship' AS t
    UNION ALL
    SELECT 'novel_outline' AS t
    UNION ALL
    SELECT 'novel_outline_volume' AS t
    UNION ALL
    SELECT 'novel_plot_beat' AS t
    UNION ALL
    SELECT 'novel_volume_character' AS t
    UNION ALL
    SELECT 'app_outline_ledger' AS t
    UNION ALL
    SELECT 'app_outline_plan_draft' AS t
    UNION ALL
    SELECT 'novel_chapter' AS t
    UNION ALL
    SELECT 'novel_fact' AS t
    UNION ALL
    SELECT 'app_health_snapshot' AS t
    UNION ALL
    SELECT 'app_character_alias' AS t
    UNION ALL
    SELECT 'novel_chapter_character' AS t
    UNION ALL
    SELECT 'novel_foreshadow_chapter' AS t
    UNION ALL
    SELECT 'app_entity_review' AS t
    UNION ALL
    SELECT 'novel_foreshadow' AS t
    UNION ALL
    SELECT 'novel_misc_note' AS t
    UNION ALL
    SELECT 'novel_character_progress' AS t
    UNION ALL
    SELECT 'novel_canon_assertion' AS t
    UNION ALL
    SELECT 'app_consistency_approval' AS t
    UNION ALL
    SELECT 'app_consistency_issue' AS t
    UNION ALL
    SELECT 'app_creation_plan' AS t
    UNION ALL
    SELECT 'app_creation_entity' AS t
    UNION ALL
    SELECT 'app_creation_entity_version' AS t
    UNION ALL
    SELECT 'app_creation_message' AS t
    UNION ALL
    SELECT 'app_novel_creation_draft' AS t
) AS n
LEFT JOIN information_schema.tables AS tb
       ON tb.table_schema = DATABASE() AND tb.table_name = n.t
WHERE tb.table_name IS NULL
ORDER BY missing;

SELECT CONCAT('缺列：', n.t, '.', n.c) AS missing
FROM (
SELECT 'app_account' AS t, 'is_admin' AS c
    UNION ALL
SELECT 'app_account' AS t, 'preferences' AS c
    UNION ALL
    SELECT 'app_account' AS t, 'default_model' AS c
    UNION ALL
    SELECT 'novel_faction' AS t, 'alignment' AS c
    UNION ALL
    SELECT 'novel_faction' AS t, 'behavior' AS c
    UNION ALL
    SELECT 'app_faction_template' AS t, 'alignment' AS c
    UNION ALL
    SELECT 'app_faction_template' AS t, 'behavior' AS c
    UNION ALL
    SELECT 'novel_project' AS t, 'target_word_count' AS c
    UNION ALL
    SELECT 'novel_project' AS t, 'volume_ratio' AS c
    UNION ALL
    SELECT 'novel_project' AS t, 'is_public' AS c
    UNION ALL
    SELECT 'novel_project' AS t, 'style_baseline' AS c
    UNION ALL
    SELECT 'novel_project' AS t, 'imported_from' AS c
    UNION ALL
    SELECT 'novel_project' AS t, 'author' AS c
    UNION ALL
    SELECT 'novel_project' AS t, 'protagonist_mode' AS c
    UNION ALL
    SELECT 'novel_character' AS t, 'speech_style' AS c
    UNION ALL
    SELECT 'novel_character' AS t, 'profile_stale' AS c
    UNION ALL
    SELECT 'novel_character_relationship' AS t, 'status' AS c
    UNION ALL
    SELECT 'novel_project' AS t, 'deleted_at' AS c
    UNION ALL
    SELECT 'novel_project' AS t, 'purge_at' AS c
    UNION ALL
    SELECT 'novel_world' AS t, 'template' AS c
    UNION ALL
    SELECT 'novel_outline_volume' AS t, 'min_foreshadows' AS c
    UNION ALL
    SELECT 'novel_outline_volume' AS t, 'foreshadow_categories' AS c
    UNION ALL
    SELECT 'novel_outline_volume' AS t, 'target_word_min' AS c
    UNION ALL
    SELECT 'novel_outline_volume' AS t, 'target_word_max' AS c
    UNION ALL
    SELECT 'novel_outline_volume' AS t, 'plot_progression' AS c
    UNION ALL
    SELECT 'novel_outline_volume' AS t, 'planned_chapter_start' AS c
    UNION ALL
    SELECT 'novel_outline_volume' AS t, 'planned_chapter_end' AS c
    UNION ALL
    SELECT 'novel_chapter' AS t, 'actual_summary' AS c
    UNION ALL
    SELECT 'novel_chapter' AS t, 'opening_type' AS c
    UNION ALL
    SELECT 'novel_chapter' AS t, 'hook_type' AS c
    UNION ALL
    SELECT 'novel_chapter' AS t, 'hook_strength' AS c
    UNION ALL
    SELECT 'novel_chapter' AS t, 'fact_conflicts' AS c
    UNION ALL
    SELECT 'novel_chapter' AS t, 'check_state' AS c
    UNION ALL
    SELECT 'app_creation_plan' AS t, 'stage' AS c
    UNION ALL
    SELECT 'app_creation_plan' AS t, 'world_seed' AS c
    UNION ALL
    SELECT 'app_creation_plan' AS t, 'allocation' AS c
    UNION ALL
    SELECT 'app_creation_plan' AS t, 'seed_draft' AS c
    UNION ALL
    SELECT 'app_creation_plan' AS t, 'stage_constructs' AS c
    UNION ALL
    SELECT 'app_creation_plan' AS t, 'template_refs' AS c
    UNION ALL
    SELECT 'app_character_template' AS t, 'is_shared' AS c
    UNION ALL
    SELECT 'app_character_template' AS t, 'analysis' AS c
    UNION ALL
    SELECT 'app_character_template' AS t, 'genre' AS c
    UNION ALL
    SELECT 'app_character_template' AS t, 'category' AS c
    UNION ALL
    SELECT 'app_character_template' AS t, 'role_position' AS c
    UNION ALL
    SELECT 'app_character_template' AS t, 'role_functions' AS c
    UNION ALL
    SELECT 'app_character_template' AS t, 'lead_candidate' AS c
    UNION ALL
    SELECT 'app_character_template' AS t, 'charm' AS c
    UNION ALL
    SELECT 'app_character_template' AS t, 'factions' AS c
    UNION ALL
    SELECT 'app_character_template' AS t, 'skills' AS c
    UNION ALL
    SELECT 'app_plot_template' AS t, 'nodes' AS c
    UNION ALL
    SELECT 'app_plot_template' AS t, 'template_type' AS c
    UNION ALL
    SELECT 'app_world_template' AS t, 'analysis' AS c
    UNION ALL
    SELECT 'app_faction_template' AS t, 'faction_type' AS c
    UNION ALL
    SELECT 'app_faction_template' AS t, 'members' AS c
    UNION ALL
    SELECT 'novel_plot_beat' AS t, 'phase' AS c
    UNION ALL
    SELECT 'novel_plot_beat' AS t, 'target_words' AS c
    UNION ALL
    SELECT 'novel_plot_beat' AS t, 'next_volume_foreshadow' AS c
    UNION ALL
    SELECT 'novel_chapter' AS t, 'plot_beat_id' AS c
    UNION ALL
    SELECT 'app_creation_entity' AS t, 'finalized_version' AS c
    UNION ALL
    SELECT 'app_generation_job' AS t, 'request' AS c
) AS n
LEFT JOIN information_schema.columns AS col
       ON col.table_schema = DATABASE() AND col.table_name = n.t AND col.column_name = n.c
WHERE col.column_name IS NULL
ORDER BY missing;
