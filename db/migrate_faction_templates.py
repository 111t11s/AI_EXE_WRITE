"""Create app_faction_template for account-level faction templates."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    if inspect(engine).has_table("app_faction_template"):
        return False
    with engine.begin() as connection:
        connection.exec_driver_sql("""
CREATE TABLE IF NOT EXISTS app_faction_template (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  account_id BIGINT UNSIGNED NOT NULL,
  name VARCHAR(160) NOT NULL,
  source VARCHAR(200) NOT NULL DEFAULT '',
  genre VARCHAR(40) NOT NULL DEFAULT '',
  faction_type VARCHAR(20) NOT NULL DEFAULT '其他',
  goal TEXT NOT NULL, doctrine TEXT NOT NULL, resources TEXT NOT NULL, territory TEXT NOT NULL,
  structure TEXT NOT NULL, history TEXT NOT NULL, allies TEXT NOT NULL, enemies TEXT NOT NULL,
  conflict TEXT NOT NULL, summary TEXT NOT NULL, analysis TEXT NOT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_faction_template (account_id, name, source),
  CONSTRAINT fk_faction_template_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='势力模板库'
""")
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("势力模板表已创建" if migrate(engine) else "势力模板表已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
