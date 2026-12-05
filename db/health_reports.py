"""全书体检快照：保存、列表、与上次对比、导出用的 Markdown 渲染。"""

from sqlalchemy import (BigInteger, Column, DateTime, Integer, String, Table, Text, delete, select)
from sqlalchemy.dialects.mysql import BIGINT, LONGTEXT

from db.accounts import account_id_type, metadata, utcnow


id_type = BigInteger().with_variant(BIGINT(unsigned=True), "mysql").with_variant(Integer, "sqlite")
LONG_TYPE = Text().with_variant(LONGTEXT(), "mysql")

health_snapshot = Table(
    "app_health_snapshot", metadata,
    Column("id", id_type, primary_key=True, autoincrement=True),
    Column("account_id", account_id_type, nullable=False, index=True),
    Column("project_id", id_type, nullable=False, index=True),
    Column("report", LONG_TYPE, nullable=False),
    Column("chapters", Integer, nullable=False, default=0),
    Column("written", Integer, nullable=False, default=0),
    Column("words", Integer, nullable=False, default=0),
    Column("fix_count", Integer, nullable=False, default=0),
    Column("advise_count", Integer, nullable=False, default=0),
    Column("note_count", Integer, nullable=False, default=0),
    Column("created_at", DateTime, nullable=False, default=utcnow, index=True),
)


def _counts(report: dict) -> dict:
    findings = report.get("findings") or []
    return {
        "chapters": int((report.get("stats") or {}).get("chapters") or 0),
        "written": int((report.get("stats") or {}).get("written") or 0),
        "words": int((report.get("stats") or {}).get("words") or 0),
        "fix_count": sum(1 for row in findings if row.get("level") == "fix"),
        "advise_count": sum(1 for row in findings if row.get("level") == "advise"),
        "note_count": sum(1 for row in findings if row.get("level") == "note"),
    }


def save_snapshot(engine, project_id: int, account_id: int, report: dict) -> int:
    import json
    values = _counts(report)
    with engine.begin() as connection:
        from sqlalchemy import insert
        return connection.execute(insert(health_snapshot).values(
            account_id=account_id, project_id=project_id,
            report=json.dumps(report, ensure_ascii=False, default=str), **values)).inserted_primary_key[0]


def list_snapshots(engine, project_id: int, limit: int = 20) -> list[dict]:
    with engine.connect() as connection:
        rows = connection.execute(select(health_snapshot).where(
            health_snapshot.c.project_id == project_id,
        ).order_by(health_snapshot.c.id.desc()).limit(limit)).mappings().all()
    return [{"id": row["id"], "created_at": row["created_at"].isoformat() if row["created_at"] else None,
             "chapters": row["chapters"], "written": row["written"], "words": row["words"],
             "fix_count": row["fix_count"], "advise_count": row["advise_count"],
             "note_count": row["note_count"]} for row in rows]


def latest_snapshot(engine, project_id: int) -> dict | None:
    with engine.connect() as connection:
        row = connection.execute(select(health_snapshot).where(
            health_snapshot.c.project_id == project_id,
        ).order_by(health_snapshot.c.id.desc()).limit(1)).mappings().first()
    if row is None:
        return None
    return {"id": row["id"], "created_at": row["created_at"].isoformat() if row["created_at"] else None,
            "report": _load_report(row["report"])}


def get_snapshot(engine, project_id: int, snapshot_id: int) -> dict | None:
    with engine.connect() as connection:
        row = connection.execute(select(health_snapshot).where(
            health_snapshot.c.project_id == project_id,
            health_snapshot.c.id == snapshot_id)).mappings().first()
    if row is None:
        return None
    return {"id": row["id"], "created_at": row["created_at"].isoformat() if row["created_at"] else None,
            "report": _load_report(row["report"])}

def _load_report(value) -> dict:
    import json
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value or "{}")
    except (TypeError, ValueError):
        return {}


def delete_for_project(engine, project_id: int) -> None:
    with engine.begin() as connection:
        connection.execute(delete(health_snapshot).where(health_snapshot.c.project_id == project_id))


def finding_key(row: dict) -> str:
    return f"{row.get('kind')}|{row.get('chapter') or ''}|{row.get('detail') or ''}"


def diff_reports(previous: dict | None, current: dict) -> dict:
    """对比两次体检：统计变化 + 新出现 / 已解决 / 未变的结论。"""
    prev_stats = (previous or {}).get("stats") or {}
    cur_stats = current.get("stats") or {}
    delta = {key: int(cur_stats.get(key) or 0) - int(prev_stats.get(key) or 0)
             for key in ("chapters", "written", "words", "median", "dialogue")}
    prev_keys = {finding_key(row) for row in (previous or {}).get("findings") or []}
    cur_rows = current.get("findings") or []
    cur_keys = {finding_key(row) for row in cur_rows}
    added = [row for row in cur_rows if finding_key(row) not in prev_keys]
    resolved = [row for row in (previous or {}).get("findings") or [] if finding_key(row) not in cur_keys]
    return {
        "stats_delta": delta,
        "added_count": len(added), "resolved_count": len(resolved),
        "added": added[:30], "resolved": resolved[:30],
        "checks": current.get("checks") or [],
    }


def render_markdown(report: dict, project_title: str = "", created_at: str = "") -> str:
    """把体检报告渲染成可下载的 Markdown。"""
    stats = report.get("stats") or {}
    checks = report.get("checks") or []
    findings = report.get("findings") or []
    lines = [f"# 全书体检报告 · {project_title or '未命名作品'}",
             "",
             f"- 生成时间：{created_at or '未记录'}",
             f"- 章节：{stats.get('chapters', 0)} 章（已写 {stats.get('written', 0)} 章）",
             f"- 正文字数：{stats.get('words', 0)}，中位 {stats.get('median', 0)} 字，对话占比 {stats.get('dialogue', 0)}%",
             "", "## 检查项", "", "| 检查 | 结论 | 数量 |", "|---|---|---|"]
    level_names = {"pass": "通过", "fix": "必须处理", "advise": "建议核对", "note": "提示"}
    for check in checks:
        lines.append(f"| {check.get('name', '')} | {level_names.get(check.get('level'), check.get('level'))} | {check.get('count', 0)} |")
    lines += ["", "## 结论明细", ""]
    if not findings:
        lines.append("没有发现问题。")
    for row in findings:
        where = f"第 {row['chapter']} 章 · " if row.get("chapter") else ""
        lines.append(f"- **[{level_names.get(row.get('level'), row.get('level'))}]** {where}{row.get('detail', '')}")
    lines.append("")
    return "\n".join(lines)
