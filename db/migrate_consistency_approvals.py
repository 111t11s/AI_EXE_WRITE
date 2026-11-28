"""创建一致性修复审批表（可重复执行）。"""

from db.consistency_approvals import consistency_approval
from db.connection import get_engine


def main() -> None:
    engine = get_engine()
    try:
        consistency_approval.create(engine, checkfirst=True)
        print("一致性修复审批表已就绪")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
