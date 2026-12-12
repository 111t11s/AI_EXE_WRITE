"""Create app_world_template for account-level worldbuilding templates."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    if inspect(engine).has_table("app_world_template"):
        return False
    with engine.begin() as connection:
        connection.exec_driver_sql("""
CREATE TABLE IF NOT EXISTS app_world_template (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  account_id BIGINT UNSIGNED NOT NULL,
  name VARCHAR(160) NOT NULL,
  source VARCHAR(200) NOT NULL DEFAULT '',
  genre VARCHAR(40) NOT NULL DEFAULT '',
  era TEXT NOT NULL, main_regions TEXT NOT NULL, civilization_level TEXT NOT NULL,
  core_concept TEXT NOT NULL, special_feature TEXT NOT NULL,
  allowed TEXT NOT NULL, forbidden TEXT NOT NULL, power_core TEXT NOT NULL,
  use_conditions TEXT NOT NULL, costs TEXT NOT NULL, failure_consequences TEXT NOT NULL,
  countermeasures TEXT NOT NULL, summary TEXT NOT NULL, analysis TEXT NOT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_world_template (account_id, name, source),
  CONSTRAINT fk_world_template_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='世界观模板库'
""")
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("世界观模板表已创建" if migrate(engine) else "世界观模板表已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
