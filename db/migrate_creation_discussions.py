"""Create creation-workshop version/message tables and backfill P3 snapshots."""

from sqlalchemy import inspect, text

from db.connection import get_engine
from db.creation_plans import creation_entity_version, creation_message


def migrate(engine) -> bool:
    """Create missing tables and snapshot existing entities; return True when tables were created."""
    before = set(inspect(engine).get_table_names())
    creation_entity_version.create(engine, checkfirst=True)
    creation_message.create(engine, checkfirst=True)
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO app_creation_entity_version "
            "(account_id, entity_id, version, draft, source, created_at) "
            "SELECT e.account_id, e.id, e.version, e.draft, 'generated', e.updated_at "
            "FROM app_creation_entity AS e "
            "WHERE NOT EXISTS (SELECT 1 FROM app_creation_entity_version AS v "
            "WHERE v.entity_id = e.id AND v.version = e.version)"))
    after = set(inspect(engine).get_table_names())
    return bool(after - before)


def main() -> None:
    engine = get_engine()
    try:
        print("创作讨论表已创建" if migrate(engine) else "创作讨论表已存在，已补当前版本快照")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
