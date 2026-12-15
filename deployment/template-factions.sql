-- 角色模板 ↔ 势力模板关联：角色所属势力（可多个）与势力成员名单。
-- 可重复执行：列已存在时跳过。
SET @character_factions_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_character_template'
      AND column_name = 'factions'
);
SET @character_factions_sql := IF(
    @character_factions_exists = 0,
    "ALTER TABLE app_character_template ADD COLUMN factions TEXT NOT NULL COMMENT '所属势力 JSON' AFTER tags",
    "SELECT 'factions already exists'"
);
PREPARE character_factions_stmt FROM @character_factions_sql;
EXECUTE character_factions_stmt;
DEALLOCATE PREPARE character_factions_stmt;

SET @faction_members_exists := (
    SELECT COUNT(*) FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'app_faction_template'
      AND column_name = 'members'
);
SET @faction_members_sql := IF(
    @faction_members_exists = 0,
    "ALTER TABLE app_faction_template ADD COLUMN members TEXT NOT NULL COMMENT '成员角色名 JSON' AFTER summary",
    "SELECT 'members already exists'"
);
PREPARE faction_members_stmt FROM @faction_members_sql;
EXECUTE faction_members_stmt;
DEALLOCATE PREPARE faction_members_stmt;
