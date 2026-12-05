"""角色策略升级字段（可重复执行）。

- novel_project.protagonist_mode：主角配置 dual/single_male/single_female/ensemble
- novel_character：gender/age/appearance/speech_style/arc_stage/profile_stale
- novel_character_relationship.status：active/ended
- app_character_alias：角色别名/称谓（替代称谓不再被当成新角色）
"""

from sqlalchemy import inspect, text

from db.connection import get_engine

PROJECT_COLUMNS = {
    "protagonist_mode": "VARCHAR(24) NOT NULL DEFAULT 'dual' COMMENT '主角配置：dual/single_male/single_female/ensemble'",
}
CHARACTER_COLUMNS = {
    "gender": "VARCHAR(8) NOT NULL DEFAULT '' COMMENT '性别：男/女/空'",
    "age": "VARCHAR(40) NOT NULL DEFAULT '' COMMENT '年龄或年龄段'",
    "appearance": "VARCHAR(2000) NOT NULL DEFAULT '' COMMENT '外貌与辨识特征'",
    "speech_style": "VARCHAR(1000) NOT NULL DEFAULT '' COMMENT '说话方式与口头禅'",
    "arc_stage": "VARCHAR(40) NOT NULL DEFAULT '' COMMENT '当前处于成长弧线哪一步'",
    "profile_stale": "BOOLEAN NOT NULL DEFAULT FALSE COMMENT '档案改动后分卷档案/进展可能过期'",
}
RELATIONSHIP_COLUMNS = {
    "status": "VARCHAR(16) NOT NULL DEFAULT 'active' COMMENT 'active/ended（关系已结束或反转）'",
}
ALIAS_DDL = """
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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='角色别名/称谓'
"""


def _add_columns(engine, table: str, after: str, columns: dict) -> bool:
    existing = {column["name"] for column in inspect(engine).get_columns(table)}
    added = False
    with engine.begin() as connection:
        for name, definition in columns.items():
            if name not in existing:
                connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {definition} AFTER {after}"))
                added = True
    return added


def migrate(engine) -> bool:
    added = _add_columns(engine, "novel_project", "style_baseline", PROJECT_COLUMNS)
    added = _add_columns(engine, "novel_character", "abilities", CHARACTER_COLUMNS) or added
    added = _add_columns(engine, "novel_character_relationship", "changed_at_chapter",
                         RELATIONSHIP_COLUMNS) or added
    if not inspect(engine).has_table("app_character_alias"):
        with engine.begin() as connection:
            connection.execute(text(ALIAS_DDL))
        added = True
    return added


def main() -> None:
    engine = get_engine()
    try:
        print("角色策略字段已添加" if migrate(engine) else "角色策略字段已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
