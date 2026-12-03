"""一致性核对修复意见的审批记录。"""

import json
from datetime import timezone

from sqlalchemy import (BigInteger, Column, DateTime, ForeignKey, Integer, String, Table, Text,
                        UniqueConstraint, insert, select, update)
from sqlalchemy.dialects.mysql import BIGINT, LONGTEXT

from db.accounts import account_id_type, metadata, utcnow


id_type = BigInteger().with_variant(BIGINT(unsigned=True), "mysql").with_variant(Integer, "sqlite")
LONG_TYPE = Text().with_variant(LONGTEXT(), "mysql")
consistency_approval = Table(
    "app_consistency_approval", metadata,
    Column("id", id_type, primary_key=True, autoincrement=True),
    Column("account_id", account_id_type, ForeignKey("app_account.id", ondelete="CASCADE"),
           nullable=False, index=True),
    Column("project_id", id_type, ForeignKey("novel_project.id", ondelete="CASCADE"),
           nullable=False, index=True),
    Column("job_id", String(64), nullable=False, index=True),
    Column("issue_index", Integer, nullable=False),
    Column("payload", LONG_TYPE, nullable=False),
    Column("status", String(10), nullable=False, default="pending"),
    Column("created_at", DateTime, nullable=False, default=utcnow),
    Column("updated_at", DateTime, nullable=False, default=utcnow),
    UniqueConstraint("account_id", "job_id", "issue_index", name="uk_consistency_issue"),
)


def _load(value):
    try:
        return json.loads(value) if value else {}
    except (TypeError, ValueError):
        return {}


def save_issues(engine, account_id: int, project_id: int, job_id: str, issues: list[dict]) -> int:
    saved = 0
    with engine.begin() as connection:
        for index, issue in enumerate(issues):
            existing = connection.scalar(select(consistency_approval.c.id).where(
                consistency_approval.c.account_id == account_id,
                consistency_approval.c.job_id == job_id,
                consistency_approval.c.issue_index == index).limit(1))
            if existing:
                continue
            connection.execute(insert(consistency_approval).values(
                account_id=account_id, project_id=project_id, job_id=job_id,
                issue_index=index, payload=json.dumps(issue, ensure_ascii=False),
                status="pending", created_at=utcnow(), updated_at=utcnow()))
            saved += 1
    return saved


def list_pending(engine, account_id: int) -> list[dict]:
    rows = []
    with engine.begin() as connection:
        rows = connection.execute(select(consistency_approval).where(
            consistency_approval.c.account_id == account_id,
            consistency_approval.c.status == "pending").order_by(
            consistency_approval.c.created_at.desc(), consistency_approval.c.id.desc())).mappings().all()
    return [{
        "id": row["id"], "project_id": row["project_id"], "job_id": row["job_id"],
        "issue_index": row["issue_index"], "issue": _load(row["payload"]),
        "status": row["status"], "created_at": row["created_at"].isoformat() if row["created_at"] else None,
    } for row in rows]


def set_status(engine, account_id: int, job_id: str, issue_index: int, status: str) -> bool:
    """按核对任务和问题序号更新审批状态；修复失败可退回 pending。"""
    with engine.begin() as connection:
        result = connection.execute(update(consistency_approval).where(
            consistency_approval.c.account_id == account_id,
            consistency_approval.c.job_id == job_id,
            consistency_approval.c.issue_index == issue_index,
        ).values(status=status, updated_at=utcnow()))
        return result.rowcount > 0


def mark(engine, account_id: int, project_id: int, approval_id: int, status: str) -> bool:
    with engine.begin() as connection:
        result = connection.execute(update(consistency_approval).where(
            consistency_approval.c.id == approval_id,
            consistency_approval.c.account_id == account_id,
            consistency_approval.c.project_id == project_id,
            consistency_approval.c.status == "pending",
        ).values(status=status, updated_at=utcnow()))
        return result.rowcount > 0
