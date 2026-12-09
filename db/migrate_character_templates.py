"""创建账号级角色模板表（可重复执行）。"""

from sqlalchemy import inspect

from db.character_templates import character_template
from db.connection import get_engine


def migrate(engine) -> bool:
    if inspect(engine).has_table("app_character_template"):
        return False
    character_template.metadata.create_all(engine, tables=[character_template])
    return True


def main() -> None:
    engine = get_engine()
    try:
        print("角色模板表已创建" if migrate(engine) else "角色模板表已存在")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
