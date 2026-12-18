"""Persistent lifecycle for book-level consistency issues."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import BigInteger, Column, DateTime, Integer, MetaData, String, Table, Text, func, insert, select, update

from db.accounts import utcnow
from db.consistency_approvals import LONG_TYPE

metadata = MetaData()
row_id = BigInteger().with_variant(Integer, "sqlite")
# BIGINT UNSIGNED variants are not required for this table's read/write path;
# production DDL is authoritative and tests load database/schema.sql directly.
consistency_issue = Table(
    "app_consistency_issue", metadata,
    Column("id", row_id, primary_key=True, autoincrement=True),
    Column("project_id", row_id, nullable=False, index=True),
    Column("fingerprint", String(64), nullable=False),
    Column("source", String(16), nullable=False),
    Column("severity", String(16), nullable=False),
    Column("category", String(64), nullable=False),
    Column("title", String(500), nullable=False),
    Column("payload", LONG_TYPE, nullable=False),
    Column("evidence_chapter_ids", LONG_TYPE, nullable=False),
    Column("status", String(16), nullable=False),
    Column("first_seen_job_id", String(64), nullable=False),
    Column("last_seen_job_id", String(64), nullable=False),
    Column("first_seen_at", DateTime, nullable=False),
    Column("last_seen_at", DateTime, nullable=False),
    Column("resolved_at", DateTime, nullable=True),
    Column("waived_by", BigInteger, nullable=True),
    Column("waived_reason", LONG_TYPE, nullable=True),
    Column("waived_at", DateTime, nullable=True),
    Column("created_at", DateTime, nullable=False, server_default=func.current_timestamp()),
    Column("updated_at", DateTime, nullable=False, server_default=func.current_timestamp()),
)
ISSUE_STATUSES = {"open", "accepted", "fixing", "resolved", "waived", "stale"}
BLOCKING_STATUSES = {"open", "accepted", "fixing", "stale"}


def _load(value, default=None):
    if not value:
        return default if default is not None else []
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default if default is not None else []


def _dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def issue_fingerprint(issue: dict) -> str:
    evidence = []
    for item in issue.get("evidence") or []:
        if isinstance(item, dict):
            evidence.append([str(item.get("chapter_id")), str(item.get("quote") or "")])
    basis = issue.get("basis") if isinstance(issue.get("basis"), dict) else {}
    payload = {
        "severity": issue.get("severity") or "", "category": issue.get("category") or "",
        "title": issue.get("title") or "", "evidence": sorted(evidence),
        "basis": [basis.get("kind") or "", str(basis.get("record_id") or ""),
                  basis.get("field") or "", basis.get("quote") or ""],
    }
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def issue_chapter_ids(issue: dict) -> list[int]:
    values = set()
    for item in issue.get("evidence") or []:
        if not isinstance(item, dict) or item.get("chapter_id") is None:
            continue
        try:
            values.add(int(item["chapter_id"]))
        except (TypeError, ValueError):
            continue
    return sorted(values)


def _public(row) -> dict:
    return {
        "id": int(row["id"]), "project_id": int(row["project_id"]),
        "fingerprint": row["fingerprint"], "source": row["source"],
        "severity": row["severity"], "category": row["category"],
        "title": row["title"], "issue": _load(row["payload"], {}),
        "evidence_chapter_ids": _load(row["evidence_chapter_ids"], []),
        "status": row["status"], "first_seen_job_id": row["first_seen_job_id"],
        "last_seen_job_id": row["last_seen_job_id"],
        "first_seen_at": row["first_seen_at"].isoformat() if row.get("first_seen_at") else None,
        "last_seen_at": row["last_seen_at"].isoformat() if row.get("last_seen_at") else None,
        "resolved_at": row["resolved_at"].isoformat() if row.get("resolved_at") else None,
        "waived_by": row["waived_by"], "waived_reason": row["waived_reason"],
        "waived_at": row["waived_at"].isoformat() if row.get("waived_at") else None,
    }


def sync_book_issues(engine, project_id: int, job_id: str, issues: list[dict]) -> dict:
    """Upsert issues from a complete book audit; missing open issues resolve, waivers stay."""
    now = utcnow()
    with engine.begin() as connection:
        existing = {row["fingerprint"]: dict(row) for row in connection.execute(select(
            consistency_issue).where(consistency_issue.c.project_id == project_id)).mappings().all()}
        seen = set()
        created = updated = reopened = resolved = 0
        for issue in issues:
            fingerprint = issue_fingerprint(issue)
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            payload = _dump(issue)
            severity = str(issue.get("severity") or "minor")
            category = str(issue.get("category") or "")
            title = str(issue.get("title") or "").strip()[:500]
            evidence_ids = json.dumps(issue_chapter_ids(issue))
            previous = existing.get(fingerprint)
            if previous:
                status = previous["status"]
                resolved_at = previous.get("resolved_at")
                if status in {"resolved", "stale"}:
                    status = "open"
                    resolved_at = None
                    reopened += 1
                connection.execute(update(consistency_issue).where(
                    consistency_issue.c.id == previous["id"]).values(
                    source=str(issue.get("source") or previous.get("source") or "model"),
                    severity=severity, category=category, title=title, payload=payload,
                    evidence_chapter_ids=evidence_ids, status=status, last_seen_job_id=job_id,
                    last_seen_at=now, resolved_at=resolved_at, updated_at=now))
                updated += 1
            else:
                connection.execute(insert(consistency_issue).values(
                    project_id=project_id, fingerprint=fingerprint,
                    source=str(issue.get("source") or "model"), severity=severity,
                    category=category, title=title, payload=payload, evidence_chapter_ids=evidence_ids,
                    status="open", first_seen_job_id=job_id, last_seen_job_id=job_id,
                    first_seen_at=now, last_seen_at=now, resolved_at=None,
                    created_at=now, updated_at=now))
                created += 1
        for fingerprint, row in existing.items():
            if fingerprint in seen or row["status"] in {"resolved", "waived"}:
                continue
            connection.execute(update(consistency_issue).where(
                consistency_issue.c.id == row["id"]).values(
                status="resolved", resolved_at=now, updated_at=now))
            resolved += 1
    return {"created": created, "updated": updated, "reopened": reopened, "resolved": resolved,
            "total": len(seen)}


def list_issues(engine, project_id: int, *, status=None, severity=None, category=None,
                limit=100, offset=0) -> dict:
    statement = select(consistency_issue).where(consistency_issue.c.project_id == project_id)
    if status:
        statement = statement.where(consistency_issue.c.status == status)
    if severity:
        statement = statement.where(consistency_issue.c.severity == severity)
    if category:
        statement = statement.where(consistency_issue.c.category == category)
    with engine.connect() as connection:
        total = connection.scalar(select(func.count()).select_from(statement.subquery())) or 0
        rows = connection.execute(statement.order_by(
            consistency_issue.c.id.desc()).offset(offset).limit(limit)).mappings().all()
        counts = {}
        for row in connection.execute(select(
                consistency_issue.c.status, func.count().label("count")).where(
                consistency_issue.c.project_id == project_id).group_by(
                consistency_issue.c.status)).mappings().all():
            counts[row["status"]] = int(row["count"])
    return {"items": [_public(row) for row in rows], "total": int(total), "limit": limit,
            "offset": offset, "has_more": offset + limit < total, "status_counts": counts}


def get_issue(engine, project_id: int, issue_id: int) -> dict | None:
    with engine.connect() as connection:
        row = connection.execute(select(consistency_issue).where(
            consistency_issue.c.project_id == project_id,
            consistency_issue.c.id == issue_id)).mappings().first()
    return _public(row) if row else None


def update_issue_status(engine, project_id: int, issue_id: int, status: str, *, reason: str,
                        account_id: int) -> dict | None:
    if status not in ISSUE_STATUSES:
        return None
    now = utcnow()
    values = {"status": status, "updated_at": now}
    if status == "waived":
        values.update(waived_by=account_id, waived_reason=reason, waived_at=now, resolved_at=None)
    elif status == "resolved":
        values.update(resolved_at=now, waived_by=None, waived_reason=None, waived_at=None)
    else:
        values.update(resolved_at=None, waived_by=None, waived_reason=None, waived_at=None)
    with engine.begin() as connection:
        result = connection.execute(update(consistency_issue).where(
            consistency_issue.c.project_id == project_id,
            consistency_issue.c.id == issue_id).values(**values))
        if result.rowcount == 0:
            return None
    return get_issue(engine, project_id, issue_id)


def blocking_major_count(engine, project_id: int) -> int:
    with engine.connect() as connection:
        return int(connection.scalar(select(func.count()).select_from(consistency_issue).where(
            consistency_issue.c.project_id == project_id,
            consistency_issue.c.severity == "major",
            consistency_issue.c.status.in_(BLOCKING_STATUSES))) or 0)


def issue_count(engine, project_id: int) -> int:
    with engine.connect() as connection:
        return int(connection.scalar(select(func.count()).select_from(consistency_issue).where(
            consistency_issue.c.project_id == project_id)) or 0)


def status_map(engine, project_id: int) -> dict[str, str]:
    with engine.connect() as connection:
        rows = connection.execute(select(
            consistency_issue.c.fingerprint, consistency_issue.c.status).where(
            consistency_issue.c.project_id == project_id)).mappings().all()
    return {row["fingerprint"]: row["status"] for row in rows}
