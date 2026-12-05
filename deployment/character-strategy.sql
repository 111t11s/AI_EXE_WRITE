-- 角色策略升级：主角配置、人物声音字段、关系状态、别名表；可重复执行。
-- ⚠️ 顺序：先执行本文件，再部署/重启新代码——新代码会 SELECT 这些列/表，缺列会让角色读取 500。
-- 执行：sudo mysql --default-character-set=utf8mb4 AI_TEXT < deployment/character-strategy.sql
-- 验证：SHOW COLUMNS FROM novel_character LIKE 'speech_style';       应 1 行
--       SHOW COLUMNS FROM novel_project LIKE 'protagonist_mode';     应 1 行
--       SHOW COLUMNS FROM novel_character_relationship LIKE 'status'; 应 1 行
--       SHOW TABLES LIKE 'app_character_alias';                      应 1 行

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE()
    AND TABLE_NAME='novel_project' AND COLUMN_NAME='protagonist_mode')=0,
  'ALTER TABLE novel_project ADD COLUMN protagonist_mode VARCHAR(24) NOT NULL DEFAULT ''dual'' COMMENT ''主角配置：dual/single_male/single_female/ensemble'' AFTER style_baseline',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE()
    AND TABLE_NAME='novel_character' AND COLUMN_NAME='gender')=0,
  'ALTER TABLE novel_character ADD COLUMN gender VARCHAR(8) NOT NULL DEFAULT '''' COMMENT ''性别：男/女/空'' AFTER abilities',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE()
    AND TABLE_NAME='novel_character' AND COLUMN_NAME='age')=0,
  'ALTER TABLE novel_character ADD COLUMN age VARCHAR(40) NOT NULL DEFAULT '''' COMMENT ''年龄或年龄段'' AFTER gender',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE()
    AND TABLE_NAME='novel_character' AND COLUMN_NAME='appearance')=0,
  'ALTER TABLE novel_character ADD COLUMN appearance VARCHAR(2000) NOT NULL DEFAULT '''' COMMENT ''外貌与辨识特征'' AFTER age',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE()
    AND TABLE_NAME='novel_character' AND COLUMN_NAME='speech_style')=0,
  'ALTER TABLE novel_character ADD COLUMN speech_style VARCHAR(1000) NOT NULL DEFAULT '''' COMMENT ''说话方式与口头禅'' AFTER appearance',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE()
    AND TABLE_NAME='novel_character' AND COLUMN_NAME='arc_stage')=0,
  'ALTER TABLE novel_character ADD COLUMN arc_stage VARCHAR(40) NOT NULL DEFAULT '''' COMMENT ''当前处于成长弧线哪一步'' AFTER speech_style',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE()
    AND TABLE_NAME='novel_character' AND COLUMN_NAME='profile_stale')=0,
  'ALTER TABLE novel_character ADD COLUMN profile_stale BOOLEAN NOT NULL DEFAULT FALSE COMMENT ''档案改动后分卷档案/进展可能过期'' AFTER arc_stage',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

SET @sql = IF((SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE()
    AND TABLE_NAME='novel_character_relationship' AND COLUMN_NAME='status')=0,
  'ALTER TABLE novel_character_relationship ADD COLUMN status VARCHAR(16) NOT NULL DEFAULT ''active'' COMMENT ''active/ended（关系已结束或反转）'' AFTER changed_at_chapter',
  'SELECT 1');
PREPARE s FROM @sql; EXECUTE s; DEALLOCATE PREPARE s;

CREATE TABLE IF NOT EXISTS app_character_alias (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    project_id BIGINT UNSIGNED NOT NULL,
    character_id BIGINT UNSIGNED NOT NULL,
    alias VARCHAR(160) NOT NULL COMMENT '别名/称谓/称号',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_alias_project_alias (project_id, alias),
    KEY idx_alias_character (character_id),
    CONSTRAINT fk_alias_project FOREIGN KEY (project_id) REFERENCES novel_project(id) ON DELETE CASCADE,
    CONSTRAINT fk_alias_character FOREIGN KEY (character_id) REFERENCES novel_character(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='角色别名/称谓';
