"""Create app_plot_template for reusable plot structure templates."""

from sqlalchemy import inspect

from db.connection import get_engine


def migrate(engine) -> bool:
    if inspect(engine).has_table("app_plot_template"):
        return False
    with engine.begin() as connection:
        connection.exec_driver_sql("""
CREATE TABLE IF NOT EXISTS app_plot_template (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  account_id BIGINT UNSIGNED NOT NULL,
  name VARCHAR(160) NOT NULL,
  source VARCHAR(200) NOT NULL DEFAULT '',
  genre VARCHAR(40) NOT NULL DEFAULT '',
  summary TEXT NOT NULL,
  initiation TEXT NOT NULL,
  progression TEXT NOT NULL,
  ending TEXT NOT NULL,
  analysis TEXT NOT NULL,
  nodes LONGTEXT NOT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_plot_template (account_id, name, source),
  CONSTRAINT fk_plot_template_account FOREIGN KEY (account_id) REFERENCES app_account(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='剧情模板库'
""")
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("剧情模板表已创建" if migrate(engine) else "剧情模板表已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
