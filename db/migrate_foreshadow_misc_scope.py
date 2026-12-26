"""为伏笔增加分级、为杂记增加卷级/全局范围（可重复执行）。"""

from sqlalchemy import inspect, text

from db.connection import get_engine


FORESHADOW_COLUMNS = (
    ("level", "VARCHAR(16) NOT NULL DEFAULT 'book' COMMENT 'short/volume/book' AFTER category"),
    ("target_volume_id", "BIGINT UNSIGNED NULL COMMENT '卷级伏笔的目标卷' AFTER level"),
)
MISC_COLUMNS = (
    ("scope", "VARCHAR(16) NOT NULL DEFAULT 'global' COMMENT 'volume/global' AFTER note_type"),
    ("volume_id", "BIGINT UNSIGNED NULL COMMENT '卷级杂记所属卷' AFTER scope"),
    ("merged_global_id", "BIGINT UNSIGNED NULL COMMENT '归并后的全局杂记' AFTER last_chapter_id"),
    ("merged_volume_id", "BIGINT UNSIGNED NULL COMMENT '归并来源卷' AFTER merged_global_id"),
    ("merged_at", "DATETIME NULL COMMENT '归并时间' AFTER merged_volume_id"),
    ("manual_override", "TINYINT(1) NOT NULL DEFAULT 0 COMMENT '用户手工编辑保护' AFTER merged_at"),
)


def migrate(engine) -> bool:
    changed = False
    inspector = inspect(engine)
    tables = {"novel_foreshadow": FORESHADOW_COLUMNS, "novel_misc_note": MISC_COLUMNS}
    with engine.begin() as connection:
        for table_name, columns in tables.items():
            existing = {column["name"] for column in inspector.get_columns(table_name)}
            for name, definition in columns:
                if name not in existing:
                    connection.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {name} {definition}"))
                    changed = True
        indexes = {row["name"] for row in inspector.get_indexes("novel_foreshadow")}
        if "idx_foreshadow_project_level" not in indexes:
            connection.execute(text(
                "ALTER TABLE novel_foreshadow ADD KEY idx_foreshadow_project_level (project_id, level)"))
            changed = True
        misc_indexes = {row["name"] for row in inspector.get_indexes("novel_misc_note")}
        if "uk_misc_note_project_type_title" in misc_indexes:
            connection.execute(text(
                "ALTER TABLE novel_misc_note DROP INDEX uk_misc_note_project_type_title"))
            changed = True
        if "idx_misc_note_project_scope_volume_type_title" not in misc_indexes:
            connection.execute(text(
                "ALTER TABLE novel_misc_note ADD KEY idx_misc_note_project_scope_volume_type_title "
                "(project_id, scope, volume_id, note_type, title)"))
            changed = True
        fk_names = {row["name"] for row in inspector.get_foreign_keys("novel_foreshadow")}
        if "fk_foreshadow_target_volume" not in fk_names:
            connection.execute(text(
                "ALTER TABLE novel_foreshadow ADD CONSTRAINT fk_foreshadow_target_volume "
                "FOREIGN KEY (target_volume_id) REFERENCES novel_outline_volume(id) ON DELETE SET NULL"))
            changed = True
        misc_fk_names = {row["name"] for row in inspector.get_foreign_keys("novel_misc_note")}
        if "fk_misc_note_volume" not in misc_fk_names:
            connection.execute(text(
                "ALTER TABLE novel_misc_note ADD CONSTRAINT fk_misc_note_volume "
                "FOREIGN KEY (volume_id) REFERENCES novel_outline_volume(id) ON DELETE SET NULL"))
            changed = True
        if "fk_misc_note_merged_volume" not in misc_fk_names:
            connection.execute(text(
                "ALTER TABLE novel_misc_note ADD CONSTRAINT fk_misc_note_merged_volume "
                "FOREIGN KEY (merged_volume_id) REFERENCES novel_outline_volume(id) ON DELETE SET NULL"))
            changed = True
    return changed


def main() -> None:
    engine = get_engine()
    try:
        print("伏笔分级与杂记范围字段已更新" if migrate(engine) else "伏笔分级与杂记范围字段已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
