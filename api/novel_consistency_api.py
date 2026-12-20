"""Consistency checks and explicitly adopted repairs of cited chapters."""

import asyncio
import hashlib
import json
import re
from copy import deepcopy
from uuid import uuid4
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select, text, update
from starlette.concurrency import run_in_threadpool

from agents import writing_agents as agents
from agents.llm_streaming import emit_generation_event
from api import generation_jobs
from api.account_api import CurrentAccount
from api.database import Database, transaction
from api.novel_schemas import RowId
from api.novel_crud_api import get_row, response_row, storage_values
from api.character_progress import replace_progress
from api.novel_tables import tables
from api.novel_writing_api import (compute_health, all_context_rows, chapter_context, character_context, generate,
                                   latest_outline_id, load_context, read)
from api.novel_writing_store import insert_row, save_rewritten_draft
from api.ownership import require_resource
from api.consistency_scope import (ConsistencyContextError, build_consistency_scope)
from api.writing_schemas import (ConsistencyReceipt, ConsistencyRepairRequest, ConsistencyRequest,
                                 ConsistencyChunkReport, ConsistencyIssue, ConsistencyReport,
                                 ConsistencySuggestion, EntityDiscoveryReport,
                                  ExistingEntityRequest, WritingInput, BookPlanRequest, BookPlanReceipt)
from db.connection import legacy_json_columns
from db import entity_reviews as review_db
from db import character_aliases as alias_db
from db import foreshadows as foreshadow_db
from db import misc_notes as misc_db
from db import consistency_approvals as consistency_approval_db
from db import consistency_issues as consistency_issue_db
from db import generation_jobs as job_db
from core.app_logging import get_logger


router = APIRouter(prefix="/writing", tags=["小说一致性核对"])
logger = get_logger("novel_consistency")
MAX_CHAPTER_TEXT = 120000
# 伏笔回收的双重核对：最多额外读取几章预埋正文，以及单章/合计字符上限。
MAX_PAYOFF_PAIRS = 8
PAYOFF_CHAPTER_CHARS = 4000
TOTAL_PAYOFF_CHARS = 18000
AUTO_FULL_CHANGE_THRESHOLD = 3
GLOBAL_REPAIR_BASIS_KINDS = {"project", "world", "region", "power_system", "power_rank",
                             "cheat_system", "faction", "outline", "volume", "plot_beat"}


def repair_scope(issue) -> str:
    """World/project/outline-derived issues are global prescriptive repairs."""
    basis = issue.get("basis") if isinstance(issue.get("basis"), dict) else {}
    if basis.get("kind") in GLOBAL_REPAIR_BASIS_KINDS or issue.get("category") == "world":
        return "global"
    return "local"
AUTO_CONSISTENCY_PENDING = {}


_REPAIR_LOCKS = {}


def repair_lock(project_id):
    """同一本书的采纳修复串行执行，前一个修复保存后后一个再读取最新快照。"""
    loop = asyncio.get_running_loop()
    return _REPAIR_LOCKS.setdefault((id(loop), int(project_id)), asyncio.Lock())
MAX_CONTEXT = 200000
CHAPTER_FIELDS = ("id", "project_id", "volume_id", "chapter_number", "title", "summary", "content", "status")


def chapter_fingerprint(chapter):
    value = {key: chapter[key] for key in CHAPTER_FIELDS}
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

# Only story fields can establish a discrepancy; IDs, timestamps and workflow
# status strings are not evidence of a narrative contradiction.
BASIS_FIELDS = {
    "project": {"setting", "tone", "premise", "protagonist_goal"},
    "outline": {"summary", "central_conflict", "themes"},
    "volume": {"summary", "protagonist_goal", "main_conflict", "climax", "ending_hook"},
    "plot_beat": {"title", "summary", "foreshadowing"},
    "character": {"name", "role", "summary", "personality", "background", "goal", "motivation", "weakness", "character_arc", "abilities", "status"},
    "character_relationship": {"relationship_type", "description"},
    "volume_character": {"scenes"},
    "world": {"summary", "era", "history", "rules", "cultures"},
    "region": {"name", "description", "climate", "resources", "locations"},
    "power_system": {"name", "source", "rules", "limitations", "growth_rules"},
    "power_rank": {"name", "description", "breakthrough_condition", "capabilities"},
    "cheat_system": {"name", "cheat_type", "origin", "functions", "limitations", "costs", "growth_path", "story_secret"},
    "faction": {"name", "faction_type", "alignment", "behavior", "summary", "goal", "leader", "territory",
                "strengths", "weaknesses", "relationships"},
    "foreshadow": {"title", "category", "summary", "details", "status"},
    "chapter": {"summary", "content"},
}


def resolve_outline_id(engine, project_id, chapter_ids):
    """按所选章节所属分卷反查对应大纲；没有绑定分卷时回退到最新大纲。"""
    chapter, volume, outline = tables["novel_chapter"], tables["novel_outline_volume"], tables["novel_outline"]
    with transaction(engine) as connection:
        outline_ids = set(connection.scalars(select(volume.c.outline_id).select_from(
            chapter.join(volume, chapter.c.volume_id == volume.c.id)
        ).where(chapter.c.project_id == project_id, chapter.c.id.in_(chapter_ids))).all())
        if len(outline_ids) > 1:
            raise HTTPException(422, "所选章节分属不同大纲版本的分卷，请只选择同一版本分卷下的章节")
        if outline_ids:
            outline_id = outline_ids.pop()
            if connection.scalar(select(outline.c.project_id).where(outline.c.id == outline_id)) != project_id:
                raise HTTPException(404, "章节关联的大纲不属于当前小说")
            return outline_id
    latest = latest_outline_id(engine, project_id)
    if latest is None:
        raise HTTPException(409, "这本小说还没有大纲，请先生成大纲再核对")
    return latest


def resolve_outline(engine, project_id, payload):
    """旧客户端仍可显式传 outline_id；未传时按章节关联补上。"""
    if payload.outline_id is not None:
        return payload
    return payload.model_copy(update={"outline_id": resolve_outline_id(engine, project_id, payload.chapter_ids)})


def auto_consistency_scope(engine, project_id, chapter_id):
    """自动核对范围：触发章节所属大纲下所有已有正文的章节。"""
    chapter, volume, outline = tables["novel_chapter"], tables["novel_outline_volume"], tables["novel_outline"]
    with transaction(engine) as connection:
        trigger = connection.execute(select(
            chapter.c.project_id, chapter.c.volume_id, chapter.c.content, chapter.c.chapter_number,
        ).where(chapter.c.id == chapter_id)).mappings().first()
        if trigger is None or int(trigger["project_id"]) != int(project_id):
            return None, []
        outline_id = None
        if trigger["volume_id"] is not None:
            outline_id = connection.scalar(select(volume.c.outline_id).where(
                volume.c.id == trigger["volume_id"]))
        if outline_id is None:
            outline_id = connection.scalar(select(outline.c.id).where(
                outline.c.project_id == project_id).order_by(
                outline.c.version_no.desc(), outline.c.id.desc()).limit(1))
        if outline_id is None:
            return None, []
        if connection.scalar(select(outline.c.project_id).where(outline.c.id == outline_id)) != int(project_id):
            return None, []
        rows = connection.execute(select(
            chapter.c.id, chapter.c.content, chapter.c.chapter_number,
        ).select_from(chapter.join(volume, chapter.c.volume_id == volume.c.id)).where(
            chapter.c.project_id == project_id, volume.c.outline_id == outline_id,
        ).order_by(chapter.c.chapter_number, chapter.c.id)).mappings().all()
    selected = [(int(row["chapter_number"]), int(row["id"])) for row in rows if (row["content"] or "").strip()]
    # 未绑定分卷的章节不在大纲下；若它就是触发章节，仍纳入本次核对。
    if trigger["volume_id"] is None and (trigger["content"] or "").strip() and \
            all(row_id != int(chapter_id) for _, row_id in selected):
        selected.append((int(trigger["chapter_number"]), int(chapter_id)))
    selected.sort()
    return int(outline_id), [row_id for _, row_id in selected]


def auto_consistency_due(engine, project_id, chapter_id):
    """单章保存后是否达到下一次自动全量核对的阈值。"""
    outline_id, chapter_ids = auto_consistency_scope(engine, project_id, chapter_id)
    if outline_id is None or not chapter_ids:
        return False
    latest = job_db.latest_auto_result(engine, project_id, outline_id)
    if latest is None:
        return True
    baseline = latest["result"].get("chapter_fingerprints") or {}
    if not baseline:
        return True
    chapter = tables["novel_chapter"]
    with transaction(engine) as connection:
        rows = connection.execute(select(chapter).where(
            chapter.c.id.in_(chapter_ids))).mappings().all()
    current = {str(row["id"]): chapter_fingerprint(dict(row)) for row in rows}
    changed = sum(1 for key, fingerprint in current.items() if baseline.get(key) != fingerprint)
    return changed >= AUTO_FULL_CHANGE_THRESHOLD


def auto_consistency_plan(engine, project_id, chapter_id, *, force_full=False):
    """决定本次自动核对是全量还是变更增量，并返回可复用的基准报告。"""
    outline_id, all_ids = auto_consistency_scope(engine, project_id, chapter_id)
    if outline_id is None or not all_ids:
        return None
    baseline = None if force_full else job_db.latest_auto_result(engine, project_id, outline_id)
    baseline_result = baseline["result"] if baseline else None
    baseline_fps = (baseline_result or {}).get("chapter_fingerprints") or {}
    if force_full or not baseline_result or not baseline_fps or not baseline_result.get("chapters"):
        return {"outline_id": outline_id, "chapter_ids": all_ids, "scope_chapter_ids": all_ids,
                "mode": "full", "baseline": baseline, "changed_chapter_ids": []}
    chapter = tables["novel_chapter"]
    with transaction(engine) as connection:
        rows = {int(row["id"]): dict(row) for row in connection.execute(
            select(chapter).where(chapter.c.id.in_(all_ids))).mappings()}
    current = {str(chapter_id): chapter_fingerprint(rows[chapter_id]) for chapter_id in all_ids}
    changed = {int(key) for key, fingerprint in current.items() if baseline_fps.get(key) != fingerprint}
    if not changed:
        return None
    positions = {int(chapter_id): index for index, chapter_id in enumerate(all_ids)}
    scope = set(changed)
    for chapter_id in changed:
        index = positions.get(int(chapter_id))
        if index is None:
            continue
        if index > 0:
            scope.add(int(all_ids[index - 1]))
        if index + 1 < len(all_ids):
            scope.add(int(all_ids[index + 1]))
    scope_ids = [int(chapter_id) for chapter_id in all_ids if int(chapter_id) in scope]
    mode = "full" if len(scope_ids) == len(all_ids) else "incremental"
    return {"outline_id": outline_id, "chapter_ids": all_ids, "scope_chapter_ids": scope_ids,
            "mode": mode, "baseline": baseline, "changed_chapter_ids": sorted(changed)}


def merge_incremental_auto_report(report, baseline, audited_ids, all_ids, baseline_job_id):
    """把本次变更章节的结果与上次自动核对基线合并为一份“覆盖全书”的最新报告。"""
    base = baseline or {}
    audited = {str(int(chapter_id)) for chapter_id in audited_ids}
    all_set = {int(chapter_id) for chapter_id in all_ids}
    base_issues = []
    for issue in base.get("issues") or []:
        evidence = issue.get("evidence") or []
        if any(str(item.get("chapter_id")) in audited for item in evidence):
            continue
        if any(item.get("chapter_id") is None or int(item.get("chapter_id")) not in all_set
               for item in evidence):
            continue
        # 旧报告可能带有审批运行态字段，只保留 ConsistencyIssue 允许的字段。
        clean = {key: issue.get(key) for key in (
            "severity", "category", "title", "evidence", "basis", "explanation", "suggestion")
            if key in issue}
        try:
            base_issues.append(ConsistencyIssue.model_validate(clean).model_dump(mode="json"))
        except Exception:
            continue
    new_issues = [issue.model_dump(mode="json") for issue in report.issues]
    combined_issues = [*base_issues, *new_issues]

    chapters = {}
    for row in base.get("chapters") or []:
        if row.get("chapter_id") is None or int(row["chapter_id"]) not in all_set:
            continue
        chapters[int(row["chapter_id"])] = {
            "chapter_id": int(row["chapter_id"]),
            "chapter_number": row.get("chapter_number"),
            "title": row.get("title") or "",
        }
    for row in report.chapters:
        chapters[int(row.chapter_id)] = {
            "chapter_id": int(row.chapter_id),
            "chapter_number": row.chapter_number,
            "title": row.title or "",
        }

    def unique_refs(rows):
        seen, result = set(), []
        for row in rows:
            key = (row.get("kind"), str(row.get("record_id")))
            if key in seen:
                continue
            seen.add(key)
            result.append({"kind": row.get("kind"), "record_id": row.get("record_id"),
                           "label": row.get("label") or ""})
        return result

    fingerprints = dict(base.get("chapter_fingerprints") or {})
    fingerprints = {key: value for key, value in fingerprints.items()
                    if key.isdigit() and int(key) in all_set}
    fingerprints.update(report.chapter_fingerprints)
    limitations = [*report.limitations,
                   f"本次自动核对为增量重查：仅重查 {len(audited_ids)} 章及其相邻章节，"
                   f"其余章节沿用上次成功自动核对（任务 {baseline_job_id}）的结论；"
                   "跨章问题可能未被本次重查完整覆盖。"]
    values = report.model_dump(mode="json")
    values.update({
        "issues": combined_issues,
        "verdict": "drifted" if combined_issues else report.verdict,
        "chapters": sorted(chapters.values(), key=lambda row: (row.get("chapter_number") or 0,
                                                                row.get("chapter_id") or 0)),
        "chapter_fingerprints": fingerprints,
        "references": unique_refs([
            *(base.get("references") or []),
            *[row.model_dump(mode="json") for row in report.references],
        ]),
        "reference_materials": unique_refs([
            *(base.get("reference_materials") or []),
            *[row.model_dump(mode="json") for row in report.reference_materials],
        ]),
        "limitations": list(dict.fromkeys(limitations))[:20],
        "auto_scope": "incremental",
        "audited_chapter_ids": list(audited_ids),
        "baseline_job_id": baseline_job_id,
    })
    return ConsistencyReceipt.model_validate(values)


def merge_final_book_reports(reports):
    """Merge independent book-audit passes by issue fingerprint, keeping the stricter finding."""
    if not reports:
        raise HTTPException(500, "最终核对缺少报告")
    merged, order = {}, []
    rank = {"minor": 1, "major": 2}
    for report in reports:
        for issue in report.issues:
            payload = issue.model_dump(mode="json")
            fingerprint = consistency_issue_db.issue_fingerprint(payload)
            if fingerprint not in merged:
                merged[fingerprint] = issue
                order.append(fingerprint)
            elif rank.get(issue.severity, 0) > rank.get(merged[fingerprint].severity, 0):
                merged[fingerprint] = issue
    issues = [merged[key] for key in order]
    first = reports[0]
    limitations = list(dict.fromkeys([
        *(first.limitations or []),
        f"最终核对使用 {len(reports)} 轮独立采样并按问题指纹合并；重复问题只保留更严格的一条。",
    ]))
    verdict = "drifted" if issues else (
        "insufficient" if any(report.verdict == "insufficient" for report in reports) else "consistent")
    return first.model_copy(update={
        "issues": issues, "verdict": verdict, "limitations": limitations[:20],
        "audit_mode": "final", "audit_passes": len(reports),
    })


def chapter_outline_representatives(engine, project_id, chapter_ids):
    """批量生成完成后，每个受影响大纲只挑一个触发章节。"""
    chapter, volume = tables["novel_chapter"], tables["novel_outline_volume"]
    with transaction(engine) as connection:
        rows = connection.execute(select(chapter.c.id, volume.c.outline_id).select_from(
            chapter.outerjoin(volume, chapter.c.volume_id == volume.c.id)).where(
            chapter.c.project_id == project_id, chapter.c.id.in_(chapter_ids))).mappings().all()
    groups = {}
    for row in rows:
        groups.setdefault(row["outline_id"], int(row["id"]))
    return [groups[key] for key in sorted(groups, key=lambda value: (value is None, value or 0))]


def require_selection(engine, project_id, payload, account_id, *, enforce_body_limit=True):
    require_resource(engine, "novel_project", project_id, account_id)
    outline, chapter = tables["novel_outline"], tables["novel_chapter"]
    with transaction(engine) as connection:
        if connection.scalar(select(outline.c.project_id).where(outline.c.id == payload.outline_id)) != project_id:
            raise HTTPException(404, "所选大纲不存在或不属于当前小说")
        rows = connection.execute(select(chapter.c.id, chapter.c.content).where(
            chapter.c.project_id == project_id, chapter.c.id.in_(payload.chapter_ids))).mappings().all()
        if len(rows) != len(payload.chapter_ids):
            raise HTTPException(404, "所选章节不存在或不属于当前小说")
        validate_bodies(rows, enforce_limit=enforce_body_limit)


def validate_bodies(chapters, *, enforce_limit=True):
    if any(not row["content"].strip() for row in chapters):
        raise HTTPException(409, "所选章节中有尚无正文的章节，请先完成正文或取消勾选")
    if enforce_limit and sum(len(row["content"]) for row in chapters) > MAX_CHAPTER_TEXT:
        raise HTTPException(422, "所选正文超过单次核对上限 120000 字符，请分批选择章节")


def payoff_pairs(foreshadows, chapter_ids):
    """找出「回收章节在本次范围内、预埋章节在范围外」的伏笔，供双重核对使用。"""
    pairs, seen = [], set()
    selected = {int(value) for value in chapter_ids}
    for row in foreshadows or []:
        planted = row.get("planted_chapter_id")
        consumed = row.get("consumed_chapter_id")
        if not planted or consumed is None or int(consumed) not in selected or int(planted) in selected:
            continue
        key = (row.get("id"), int(planted), int(consumed))
        if key in seen:
            continue
        seen.add(key)
        pairs.append({
            "foreshadow_id": row.get("id"), "title": row.get("title") or "未命名伏笔",
            "category": row.get("category") or "other", "summary": row.get("summary") or "",
            "planted_chapter_id": int(planted), "consumed_chapter_id": int(consumed),
            "status": row.get("status") or "",
        })
    return pairs[:MAX_PAYOFF_PAIRS]


async def payoff_chapters(session, project_id, pairs):
    """读取伏笔的预埋章节正文；这些章节不计入核对范围，只用于伏笔前后比对。"""
    grouped = {}
    for pair in pairs:
        grouped.setdefault(pair["planted_chapter_id"], []).append(pair)
    rows, used = [], 0
    for chapter_id, related in grouped.items():
        remaining = TOTAL_PAYOFF_CHARS - used
        if remaining <= 0:
            break
        try:
            row = await read(session, "chapter", chapter_id)
        except Exception:
            # 预埋章节可能已被删除或无权读取；跳过不影响本次核对。
            logger.warning("伏笔预埋章节读取失败，已跳过：chapter_id=%s", chapter_id)
            continue
        if row.get("project_id") != project_id:
            continue
        snippet = (row.get("content") or "")[:min(PAYOFF_CHAPTER_CHARS, remaining)]
        used += len(snippet)
        rows.append({
            **{key: row[key] for key in CHAPTER_FIELDS[:-1]}, "content": snippet,
            "foreshadow_ids": [item["foreshadow_id"] for item in related],
            "foreshadow_titles": [item["title"] for item in related],
        })
    return rows


async def consistency_context(session, project_id, payload, auto=False):
    context, _ = await character_context(session, project_id, payload.outline_id, max_chars=None)
    if not context["characters"]:
        raise HTTPException(409, "请先建立人物档案，再进行一致性核对")
    character_ids = {row["id"] for row in context["characters"]}
    context["character_relationships"] = []
    for character_id in sorted(character_ids):
        relationships = await all_context_rows(session, "character_relationship", source_character_id=character_id)
        context["character_relationships"].extend(
            row for row in relationships if row["target_character_id"] in character_ids)
    chapters = []
    for chapter_id in payload.chapter_ids:
        row = await read(session, "chapter", chapter_id)
        if row["project_id"] != project_id:
            raise HTTPException(404, "所选章节不存在或不属于当前小说")
        chapters.append({key: row[key] for key in CHAPTER_FIELDS})
    chapters.sort(key=lambda row: row["chapter_number"])
    validate_bodies(chapters, enforce_limit=not auto)
    notes = [
        ("自动核对范围为本次触发章节所属大纲下所有已有正文章节；未写章节不参与。"
         if auto else "只核对所选章节，未选章节未读取正文；结论基于任务读取时的资料快照，不代表全书评价。"),
        "以已保存的大纲、人物及相关档案为准；资料没有明确约束或缺少对应时期信息时，不凭常识、类型套路或个人偏好认定偏移。",
    ]
    if not context["character_relationships"]:
        notes.append("尚无人物关系档案；人物关系仅依据已提供的档案和正文，未记载的关系不作推断。")
    if any(right["chapter_number"] != left["chapter_number"] + 1 for left, right in zip(chapters, chapters[1:])):
        notes.append("选择的章号不连续，间隔章节中的事件未知，不据此认定因果缺失或人物突变。")
    volumes = {row["id"] for row in context["volumes"]}
    if any(row["volume_id"] not in volumes for row in chapters):
        notes.append("部分章节未绑定核对大纲的分卷；本次以该大纲版本为对照基准。")
    context.update(selected_chapters=chapters, scope_notes=notes)
    # 原始资料只在后端用于精确校验；发给模型的阶段上下文由 consistency_scope 裁剪。
    if not auto and len(json.dumps(context, ensure_ascii=False, default=str)) > 800000:
        raise HTTPException(422, "小说资料总量过大，请先精简世界观、人物关系或分卷资料")
    return context


async def book_consistency_context(session, project_id, payload, auto=False):
    """全书级核对上下文：读取项目全部大纲/分卷/剧情节点，而不是单卷大纲。"""
    context, _ = await character_context(session, project_id, None, max_chars=None)
    if not context["characters"]:
        raise HTTPException(409, "请先建立人物档案，再进行一致性核对")
    character_ids = {row["id"] for row in context["characters"]}
    context["character_relationships"] = []
    for character_id in sorted(character_ids):
        relationships = await all_context_rows(session, "character_relationship", source_character_id=character_id)
        context["character_relationships"].extend(
            row for row in relationships if row["target_character_id"] in character_ids)
    outlines = await all_context_rows(session, "outline", project_id=project_id)
    if not outlines:
        raise HTTPException(409, "这本小说还没有大纲，请先生成大纲再核对")
    outlines = sorted(outlines, key=lambda row: (row.get("version_no") or 0, row["id"]))
    context["outlines"] = outlines
    context["outline"] = outlines[-1]
    volumes = []
    for outline in outlines:
        rows = await all_context_rows(session, "outline_volume", outline_id=outline["id"])
        for volume in rows:
            raw_beats = await all_context_rows(session, "plot_beat", volume_id=volume["id"])
            ordered = sorted(raw_beats, key=lambda row: (row.get("sort_order") or 0, row["id"]))
            beats = [{**row, "node_number": index,
                      "node_label": f"第{volume['volume_number']}卷第{index}节点"}
                     for index, row in enumerate(ordered, 1)]
            cast = await all_context_rows(session, "volume_character", volume_id=volume["id"])
            volumes.append({**volume, "beats": beats, "cast": cast})
    context["volumes"] = sorted(volumes, key=lambda row: (
        row.get("volume_number") or 0, row.get("id") or 0))
    chapters = []
    for chapter_id in payload.chapter_ids:
        row = await read(session, "chapter", chapter_id)
        if row["project_id"] != project_id:
            raise HTTPException(404, "所选章节不存在或不属于当前小说")
        chapters.append({key: row[key] for key in CHAPTER_FIELDS})
    chapters.sort(key=lambda row: row["chapter_number"])
    validate_bodies(chapters, enforce_limit=False)
    notes = [
        "本次为全书一致性核对：覆盖项目当前全部已有正文章节；未写章节不参与。",
        "以已保存的各卷大纲、人物及相关档案为准；资料没有明确约束或缺少对应时期信息时，不凭常识、类型套路或个人偏好认定偏移。",
    ]
    if not context["character_relationships"]:
        notes.append("尚无人物关系档案；人物关系仅依据已提供的档案和正文，未记载的关系不作推断。")
    if any(right["chapter_number"] != left["chapter_number"] + 1 for left, right in zip(chapters, chapters[1:])):
        notes.append("选择的章号不连续，间隔章节中的事件未知，不据此认定因果缺失或人物突变。")
    volume_ids = {row["id"] for row in context["volumes"]}
    if any(row.get("volume_id") not in volume_ids for row in chapters):
        notes.append("部分章节未绑定当前项目的大纲分卷；本次以项目全部大纲版本为对照基准。")
    context.update(selected_chapters=chapters, scope_notes=notes, book_scope=True)
    return context


def reference_records(context):
    """Use exactly the MCP snapshot passed to the model for citation checks."""
    references = {}
    for kind, rows in (("project", [context["project"]]),
                       ("outline", context.get("outlines") or [context["outline"]]), ("world", [context["world"]]),
                       ("character", context["characters"]), ("volume", context["volumes"]),
                       ("character_relationship", context["character_relationships"]),
                       ("volume_character", [row for volume in context["volumes"] for row in volume["cast"]]),
                       ("plot_beat", [beat for volume in context["volumes"] for beat in volume["beats"]]),
                       *((kind, context.get(key, [])) for kind, key in (
                           ("region", "region"), ("power_system", "power_system"), ("power_rank", "power_ranks"),
                           ("cheat_system", "cheat_system"), ("faction", "faction"),
                           ("foreshadow", "foreshadows"))),
                       ("chapter", [*context["selected_chapters"], *(context.get("payoff_chapters") or [])])):
        references.update({(kind, row["id"]): row for row in rows})
    return references


def reference_label(kind, row, context):
    characters = {person["id"]: person["name"] for person in context["characters"]}
    if kind == "outline":
        return row.get("title") or row.get("name") or f"大纲 v{row.get('version_no', context['outline'].get('version_no', 0))}"
    if kind == "foreshadow":
        return f"伏笔 · {row.get('title', '')}"
    if kind == "character_relationship":
        return f"{characters[row['source_character_id']]} → {characters[row['target_character_id']]}"
    if kind == "volume_character":
        volume = next((volume for volume in context["volumes"] if volume["id"] == row.get("volume_id")), None)
        if volume is None:
            return f"{characters.get(row.get('character_id'), '未找到人物')} · 角色阶段档案"
        return f"{characters.get(row.get('character_id'), '未找到人物')} · 第 {volume['volume_number']} 卷 · {volume['title']}"
    return row.get("name") or row.get("title") or f"大纲 v{context['outline']['version_no']}"


def issue_problem(issue, chapters, references):
    """返回该问题引文校验失败的原因；通过校验时返回 None。"""
    for evidence in issue.evidence:
        chapter = chapters.get(evidence.chapter_id)
        if chapter is None:
            return f"引用了未选择的章节 {evidence.chapter_id}"
        if not _quote_in(chapter["content"], evidence.quote):
            return "章节引文无法逐字匹配"
    basis = issue.basis
    if basis.field not in BASIS_FIELDS[basis.kind]:
        return f"不允许引用字段 {basis.field}"
    row = references.get((basis.kind, basis.record_id))
    value = row.get(basis.field) if row is not None else None
    if not isinstance(value, str) or not _quote_in(value, basis.quote):
        return "对照依据引文无法逐字匹配"
    if basis.kind == "chapter" and (
            issue.category != "continuity" or any(evidence.chapter_id == basis.record_id for evidence in issue.evidence)):
        return "章节不能作为本章自身的对照依据"
    return None


def validate_report(report, context):
    """逐条校验问题引文，丢弃无法核对的问题，避免一条坏引文作废整次核对。"""
    chapters = {row["id"]: row for row in context["selected_chapters"]}
    auxiliary = {row["id"]: row for row in context.get("payoff_chapters") or []}
    # 预埋章节可作为伏笔回收的对照来源，但不能替代所选章节本身。
    sources = {**auxiliary, **chapters}
    references = reference_records(context)
    used, valid, dropped = {}, [], 0
    for index, issue in enumerate(report.issues):
        try:
            problem = issue_problem(issue, sources, references)
        except Exception:
            logger.exception("核对问题引用校验异常：序号=%s，标题=%s", index + 1, issue.title)
            problem = "引用校验异常，已忽略该问题"
        if problem:
            dropped += 1
            logger.warning("核对问题未通过引用校验：序号=%s，标题=%s，原因=%s",
                           index + 1, issue.title, problem)
            continue
        valid.append(issue)
        basis = issue.basis
        row = references[(basis.kind, basis.record_id)]
        used[(basis.kind, basis.record_id)] = dict(
            kind=basis.kind, record_id=basis.record_id, label=reference_label(basis.kind, row, context))

    verdict = report.verdict
    limitations = list(report.limitations)
    if verdict == "consistent" and valid:
        verdict = "drifted"
        limitations.append("模型结论与所列问题不一致，已按可核对的问题判定为发现偏移。")
    if verdict == "drifted" and not valid:
        verdict = "insufficient"
        limitations.append("模型报告的问题依据无法在本次资料中逐字核对，未能确认偏移。")
    if dropped:
        limitations.append(f"另有 {dropped} 条问题因章节或档案引文无法逐字核对已忽略。")
    cited_auxiliary = {evidence.chapter_id for issue in valid for evidence in issue.evidence
                       if evidence.chapter_id in auxiliary}
    if cited_auxiliary:
        numbers = "、".join(str(auxiliary[chapter_id].get("chapter_number"))
                            for chapter_id in sorted(cited_auxiliary))
        limitations.append(
            f"部分问题引用了为核对伏笔回收而额外读取的预埋章节（第 {numbers} 章）；"
            "这些章节不在所选范围内，只用于伏笔前后比对。")
    cleaned = report.model_copy(update={
        "verdict": verdict, "issues": valid, "limitations": list(dict.fromkeys(limitations))})
    return cleaned, list(used.values())


def discovery_context(context, existing_misc=None):
    return {
        "project": {key: context["project"].get(key) for key in
                    ("title", "genre", "setting", "tone", "premise", "protagonist_goal")},
        "world": {key: context["world"].get(key) for key in ("summary", "era", "rules", "cultures")},
        "existing_characters": [{"id": row["id"], "name": row["name"], "role": row["role"]}
                                for row in context["characters"]],
        "existing_factions": [{"id": row["id"], "name": row["name"], "faction_type": row.get("faction_type", ""),
                               "alignment": row.get("alignment", ""), "behavior": row.get("behavior", "")}
                              for row in context.get("faction", [])],
        "existing_misc_notes": existing_misc or [],
        "chapters": [{"id": row["id"], "chapter_number": row["chapter_number"], "title": row["title"],
                      "content": row["content"]} for row in context["selected_chapters"]],
    }


def _quote_in(content: str, quote: str) -> bool:
    return quote.strip() in content or re.sub(r"\s+", "", quote) in re.sub(r"\s+", "", content)


def _misc_type(candidate) -> str:
    """模型给出 custom 时，按明确的文本线索做保守归类，避免所有杂记堆在“其他”。"""
    if candidate.note_type != "custom":
        return candidate.note_type
    text = f"{candidate.title} {candidate.summary}"
    if any(word in text for word in ("交接", "开会", "会议", "决定", "出发", "遇袭", "战斗", "冲突",
                                     "救援", "谈判", "分工", "口令", "名单", "仪式", "埋伏")):
        return "event"
    for note_type, words in (
        ("beast", ("灵兽", "妖兽", "野兽", "狼", "狐", "蛇", "鸟", "鹰")),
        ("technique", ("功法", "心法", "剑法", "刀法", "术法", "秘术", "阵法", "技能")),
        ("item", ("木片", "船票", "令牌", "丹药", "法器", "遗物", "钥匙", "地图", "信件", "物品")),
        ("passerby", ("路人", "商贩", "掌柜", "伙计", "行人", "陌生人")),
        ("location", ("渡口", "矿区", "矿道", "城镇", "村庄", "山谷", "河湾", "大殿", "楼", "街")),
    ):
        if any(word in text for word in words):
            return note_type
    return "event"


def validate_discovery(report: EntityDiscoveryReport, context) -> tuple[list[dict], list[dict]]:
    chapters = {row["id"]: row for row in context["selected_chapters"]}
    existing_characters = {row["name"].strip().casefold() for row in context["characters"]}
    # 别名/称谓不算新角色，否则「陈哥」会被重复建档。
    existing_characters |= {str(alias).strip().casefold() for alias in context.get("character_aliases") or []
                            if str(alias).strip()}
    existing_factions = {row["name"].strip().casefold() for row in context.get("faction", [])}
    items, seen = [], set()
    misc_notes = []

    def evidence_for(candidate):
        valid = []
        for entry in candidate.evidence:
            chapter = chapters.get(entry.chapter_id)
            if chapter is None or not _quote_in(chapter["content"], entry.quote):
                continue
            valid.append({"chapter_id": chapter["id"], "chapter_number": chapter["chapter_number"],
                          "quote": entry.quote.strip()})
        return valid[:5]

    for candidate in report.characters:
        name = candidate.name.strip()[:160]
        if not name or name.casefold() in existing_characters:
            continue
        evidence = evidence_for(candidate)
        if not evidence or (("character", name.casefold()) in seen):
            continue
        seen.add(("character", name.casefold()))
        details = candidate.model_dump(exclude={"evidence", "name"}, mode="json")
        items.append({"entity_type": "character", "chapter_id": evidence[0]["chapter_id"],
                      "name": name, "details": details, "evidence": evidence})

    for candidate in report.factions:
        name = candidate.name.strip()[:160]
        if not name or name.casefold() in existing_factions:
            continue
        evidence = evidence_for(candidate)
        if not evidence or (("faction", name.casefold()) in seen):
            continue
        seen.add(("faction", name.casefold()))
        details = candidate.model_dump(exclude={"evidence", "name"}, mode="json")
        items.append({"entity_type": "faction", "chapter_id": evidence[0]["chapter_id"],
                      "name": name, "details": details, "evidence": evidence})

    for candidate in report.misc_notes:
        title = candidate.title.strip()[:200]
        evidence = evidence_for(candidate)
        if not title or not evidence:
            continue
        misc_notes.append({
            "title": title, "note_type": _misc_type(candidate), "summary": candidate.summary,
            "details": candidate.details, "evidence": evidence,
        })

    items.sort(key=lambda item: 0 if item["entity_type"] == "faction" else 1)
    return items, misc_notes


async def discover_new_entities(engine, project_id, user, context, model=None, *, persist_misc=True) -> dict:
    emit_generation_event("status", message="正在从正文中整理新角色、势力和杂记…")
    try:
        existing_misc = await run_in_threadpool(misc_db.titles, engine, project_id)
        discovery_chunks = split_consistency_chunks(context["selected_chapters"])
        if len(discovery_chunks) == 1:
            report = await generate(agents.ENTITY_DISCOVERY,
                                    discovery_context(context, existing_misc),
                                    WritingInput(model=model))
        else:
            reports = []
            for chunk in discovery_chunks:
                chunk_context = {**context, "selected_chapters": chunk}
                reports.append(await generate(agents.ENTITY_DISCOVERY,
                                              discovery_context(chunk_context, existing_misc),
                                              WritingInput(model=model)))
            report = EntityDiscoveryReport(
                characters=[item for current in reports for item in current.characters][:20],
                factions=[item for current in reports for item in current.factions][:20],
                misc_notes=[item for current in reports for item in current.misc_notes][:30])
        items, misc_notes = validate_discovery(report, context)
        saved = await run_in_threadpool(review_db.save_reviews, engine, user.id, project_id, items) if items else []
        auto_approved, pending = await run_in_threadpool(
            auto_approve_pending, engine, user.id, project_id)
        misc_count = 0
        if persist_misc and misc_notes:
            chapters = {row["id"]: row for row in context["selected_chapters"]}
            outline_id = context["outline"]["id"]

            def grouped(candidates):
                result = {}
                for item in candidates:
                    chapter_id = item["evidence"][0]["chapter_id"]
                    result.setdefault(chapter_id, []).append(item)
                return result

            for chapter_id, group in grouped(misc_notes).items():
                chapter = chapters.get(chapter_id)
                if chapter is None:
                    continue
                misc_count += await run_in_threadpool(
                    misc_db.save_analysis_candidates, engine, project_id,
                    {"id": chapter["id"], "volume_id": chapter["volume_id"], "outline_id": outline_id}, group)
        if auto_approved:
            emit_generation_event("status", message=f"发现 {auto_approved} 个新角色/势力，已自动写入角色档案。")
        if pending:
            emit_generation_event("status", message=f"还有 {pending} 个新角色/势力需要人工确认。")
        if misc_count:
            emit_generation_event("status", message=f"已整理 {misc_count} 条杂记。")
        return {"saved": len(saved), "auto_approved": auto_approved,
                "pending": pending, "misc": misc_count}
    except Exception:
        logger.exception("新角色/势力/杂记识别失败；一致性报告不受影响")
        return {"saved": 0, "auto_approved": 0, "pending": 0, "misc": 0}


async def discover_chapter_entities(project_id: int, chapter_id: int, user: CurrentAccount,
                                    engine: Database, model=None) -> dict:
    """正文生成后的单章实体发现：只读本章，自动写入新角色/势力档案，杂记由自校验负责。"""
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    outline_id = await run_in_threadpool(resolve_outline_id, engine, project_id, [chapter_id])
    payload = ConsistencyRequest.model_construct(
        outline_id=outline_id, chapter_ids=[chapter_id], model=model, instruction="", thinking=None)
    context = await load_context(consistency_context, project_id, payload, True)
    alias_map = await run_in_threadpool(alias_db.aliases_by_character, engine, project_id)
    context["character_aliases"] = [alias for values in alias_map.values() for alias in values]
    return await discover_new_entities(
        engine, project_id, user, context, model=model, persist_misc=False)


STAGED_CHAPTER_LIMIT = 5
STAGED_TEXT_LIMIT = 30000
CHUNK_MAX_CHARS = 18000
CHUNK_MAX_CHAPTERS = 6


def consistency_plan_entries(chunks=None, chapter_ids=None):
    if chunks is None:
        count = max(1, (len(chapter_ids or []) + CHUNK_MAX_CHAPTERS - 1) // CHUNK_MAX_CHAPTERS)
        chunks = [None] * count
    entries = []
    for index, chunk in enumerate(chunks, 1):
        title = f"一致性分片取证 · {index}/{len(chunks)}"
        if chunk:
            title += f"（第 {chunk[0]['chapter_number']}—{chunk[-1]['chapter_number']} 章）"
        entries.append({"id": f"stage1-{index}", "stage": 1, "stage_label": "第一阶段 · 分片取证",
                        "title": title, "status": "pending", "job_id": None, "kind": "chunk"})
    entries.extend([
        {"id": "stage2", "stage": 2, "stage_label": "第二阶段 · 跨片对照",
         "title": "一致性跨片对照", "status": "pending", "job_id": None, "kind": "compare"},
        {"id": "stage3", "stage": 3, "stage_label": "第三阶段 · 程序合并",
         "title": "核对结果合并、去重与排序", "status": "pending", "job_id": None, "kind": "parent"},
        {"id": "stage4", "stage": 4, "stage_label": "第四阶段 · 逐条验证",
         "title": "逐条校验原文与档案依据", "status": "pending", "job_id": None, "kind": "parent"},
    ])
    return entries


def set_consistency_plan(entries):
    parent = generation_jobs.current_job()
    if parent is not None:
        parent.request = {**(parent.request or {}), "children_plan": entries}


def mark_consistency_plan(entry_id, status, job_id=None):
    parent = generation_jobs.current_job()
    if parent is None or not isinstance(parent.request, dict):
        return
    entries = parent.request.get("children_plan")
    if not isinstance(entries, list):
        return
    for entry in entries:
        if entry.get("id") == entry_id:
            entry["status"] = status
            if job_id:
                entry["job_id"] = job_id
            break


def split_chapter_segments(chapter, limit=CHUNK_MAX_CHARS):
    """把超长单章按段落切成多个上下文片段，章节 ID 保持不变。"""
    content = chapter.get("content") or ""
    if len(content) <= limit:
        return [chapter]
    segments, current = [], ""
    for paragraph in content.splitlines(keepends=True):
        if current and len(current) + len(paragraph) > limit:
            segments.append(current)
            current = ""
        while len(paragraph) > limit:
            segments.append(paragraph[:limit])
            paragraph = paragraph[limit:]
        current += paragraph
        if len(current) >= limit:
            segments.append(current)
            current = ""
    if current:
        segments.append(current)
    return [{**chapter, "content": segment} for segment in segments if segment]


def split_consistency_chunks(chapters):
    """Split selected chapters by a character budget, with one-chapter overlap."""
    expanded = [segment for chapter in chapters for segment in split_chapter_segments(chapter)]
    chunks = []
    current = []
    chars = 0
    for chapter in expanded:
        size = len(chapter.get("content") or "")
        if current and (len(current) >= CHUNK_MAX_CHAPTERS or chars + size > CHUNK_MAX_CHARS):
            chunks.append(current)
            # Keep the boundary segment in both chunks so cross-segment issues
            # at the split point remain visible. The final merge deduplicates.
            current = [current[-1]]
            chars = len(current[0].get("content") or "")
        current.append(chapter)
        chars += size
    if current:
        chunks.append(current)
    covered = {row["id"] for chunk in chunks for row in chunk}
    if covered != {row["id"] for row in chapters}:
        raise HTTPException(500, "分片覆盖不完整，已停止核对")
    return chunks


def issue_key(issue):
    return (
        issue.category, issue.title.strip().casefold(), issue.basis.kind,
        int(issue.basis.record_id), issue.basis.field,
        tuple(evidence.quote for evidence in issue.evidence),
    )


def compact_fact(fact):
    return {
        "chapter_id": fact.chapter_id,
        "chapter_number": fact.chapter_number,
        "summary": (fact.summary or "")[:500],
        "characters": [str(item)[:120] for item in fact.characters[:10]],
        "plot_events": [str(item)[:220] for item in fact.plot_events[:8]],
        "foreshadows": [str(item)[:180] for item in fact.foreshadows[:8]],
    }


def compact_issue(issue):
    row = issue.model_dump(mode="json")
    row["explanation"] = (row.get("explanation") or "")[:700]
    row["suggestion"] = (row.get("suggestion") or "")[:500]
    for evidence in row.get("evidence") or []:
        evidence["quote"] = (evidence.get("quote") or "")[:500]
    basis = row.get("basis") or {}
    basis["quote"] = (basis.get("quote") or "")[:400]
    return row


def merge_consistency_issues(*groups):
    merged, seen = [], set()
    for issues in groups:
        for issue in issues:
            key = issue_key(issue)
            if key not in seen:
                seen.add(key)
                merged.append(issue)
    return merged[:30]


async def staged_consistency(context, payload, account_id):
    """Map-reduce consistency: chunk facts, cross-chunk compare, merge, verify."""
    chunks = split_consistency_chunks(context["selected_chapters"])
    set_consistency_plan(consistency_plan_entries(chunks=chunks))
    chunk_reports = []
    for index, chunk in enumerate(chunks, 1):
        emit_generation_event("status", message=f"第一阶段：分片取证 {index}/{len(chunks)}，"
                                               f"第 {chunk[0]['chapter_number']}—{chunk[-1]['chapter_number']} 章…")
        scope_text = f"当前为分片 {index}/{len(chunks)}，只读取本片章节正文。"
        try:
            chunk_context = build_consistency_scope(context, chunk, include_content=True, text=scope_text)
        except ConsistencyContextError as exc:
            # 资料实在太多时先放宽一次预算；还不行才要求缩小范围，避免整次核对直接失败。
            logger.warning("分片上下文超出预算，放宽后重试：分片=%s/%s，原因=%s", index, len(chunks), exc)
            try:
                chunk_context = build_consistency_scope(
                    context, chunk, include_content=True, text=scope_text,
                    max_chars=MAX_STAGE_CONTEXT + 20000)
            except ConsistencyContextError:
                raise HTTPException(422, "本次核对章节的设定资料过多，单次核对装不下；请精简设定资料或缩小核对范围后重试")
        chunk_context["selected_chapters"] = chunk
        validation_context = {**context, "selected_chapters": context["selected_chapters"]}
        async def chunk_operation(index=index, chunk=chunk, chunk_context=chunk_context,
                                  validation_context=validation_context):
            try:
                chunk_report = await generate(agents.CONSISTENCY_EVIDENCE, chunk_context,
                                              WritingInput(model=payload.model, instruction=payload.instruction))
                dummy = ConsistencyReport(verdict="insufficient", summary="分片取证",
                                          issues=chunk_report.issues, limitations=chunk_report.limitations)
                cleaned, _ = validate_report(dummy, validation_context)
                return chunk_report.model_copy(update={"issues": cleaned.issues})
            except Exception:
                logger.exception("一致性分片取证失败，改回单分片核对：分片=%s/%s", index, len(chunks))
                fallback = await generate(agents.CONSISTENCY, chunk_context,
                                          WritingInput(model=payload.model, instruction=payload.instruction))
                fallback, _ = validate_report(fallback, validation_context)
                return ConsistencyChunkReport(
                    chunk_id=f"chunk-{index}", chapter_ids=[row["id"] for row in chunk],
                    facts=[], issues=fallback.issues, limitations=[
                        *fallback.limitations[:7], "该分片的结构化事实生成失败，已退回单分片核对。"])

        job = generation_jobs.store.start(
            account_id=account_id, key=f"consistency-chunk:{context['project']['id']}:{uuid4().hex}",
            kind="consistency_stage", title=f"一致性分片取证 · {index}/{len(chunks)}",
            project_id=context['project']['id'], resource_id=context['outline']['id'],
            request={"parent_job_id": generation_jobs.current_job_id()},
            operation=chunk_operation)
        mark_consistency_plan(f"stage1-{index}", "running", job.id)
        emit_generation_event("status", message=f"第一阶段子任务已发起：{job.title}")
        chunk_report = ConsistencyChunkReport.model_validate(await generation_jobs.store.wait(job))
        mark_consistency_plan(f"stage1-{index}", "completed", job.id)
        chunk_reports.append(chunk_report)

    chunk_payload = [{
        "chunk_id": row.chunk_id,
        "chapter_ids": row.chapter_ids,
        "facts": [compact_fact(fact) for fact in row.facts],
        "issues": [compact_issue(issue) for issue in row.issues],
        "limitations": row.limitations,
    } for row in chunk_reports]
    emitted = [issue for row in chunk_reports for issue in row.issues]
    mark_consistency_plan("stage2", "running")
    emit_generation_event("status", message=f"第二阶段：跨片对照，正在核对 {len(chunk_reports)} 个分片的事实与偏差…")
    try:
        compare_scope = build_consistency_scope(
            context, context["selected_chapters"], include_content=False,
            text=json.dumps(chunk_payload, ensure_ascii=False, default=str),
            basis_issues=emitted)
    except ConsistencyContextError as exc:
        raise HTTPException(422, str(exc))
    compare_context = {
        **compare_scope,
        "selected_chapters": [],
        "chunk_reports": chunk_payload,
        "candidate_issues": [compact_issue(issue) for issue in emitted],
        "scope_notes": [*compare_scope["scope_notes"],
                        "跨片对照只使用分片事实和候选问题，不重新读取未选章节。"],
    }
    async def compare_operation():
        return await generate(agents.CONSISTENCY_COMPARE, compare_context,
                              WritingInput(model=payload.model, instruction=payload.instruction))
    compare_job = generation_jobs.store.start(
        account_id=account_id, key=f"consistency-compare:{context['project']['id']}:{uuid4().hex}",
        kind="consistency_stage", title="一致性跨片对照", project_id=context['project']['id'],
        resource_id=context['outline']['id'], request={"parent_job_id": generation_jobs.current_job_id()},
        operation=compare_operation)
    mark_consistency_plan("stage2", "running", compare_job.id)
    emit_generation_event("status", message="第二阶段子任务已发起：一致性跨片对照")
    try:
        comparison = ConsistencyReport.model_validate(await generation_jobs.store.wait(compare_job))
    except Exception:
        logger.exception("一致性跨片对照失败，保留分片候选继续生成报告")
        comparison = ConsistencyReport(
            verdict="drifted" if emitted else "insufficient",
            summary="跨片对照未完成，已保留分片候选供核对。",
            issues=[],
            limitations=["跨片对照阶段异常，报告只包含分片取证阶段已确认的候选问题。"])

    mark_consistency_plan("stage2", "completed", compare_job.id)
    mark_consistency_plan("stage3", "running")
    emit_generation_event("status", message="第三阶段：由合并智能体去重、排序并检查候选问题…")
    issues = merge_consistency_issues(emitted, comparison.issues)
    limitations = list(dict.fromkeys([
        *context.get("scope_notes", []),
        *[item for row in chunk_reports for item in row.limitations],
        *comparison.limitations,
        f"本次分 {len(chunks)} 片取证，再进行跨片对照；分片边界章节会重叠一次。",
    ]))
    try:
        merge_scope = build_consistency_scope(
            context, context["selected_chapters"], include_content=False,
            text=json.dumps([issue.model_dump(mode="json") for issue in issues], ensure_ascii=False, default=str),
            basis_issues=issues)
    except ConsistencyContextError as exc:
        raise HTTPException(422, str(exc))
    merge_context = {
        **merge_scope, "selected_chapters": [],
        "candidate_issues": [compact_issue(issue) for issue in issues],
        "scope_notes": [*merge_scope["scope_notes"], *limitations],
    }

    async def merge_operation():
        return await generate(agents.CONSISTENCY_MERGE, merge_context,
                              WritingInput(model=payload.model, instruction=payload.instruction))

    merge_job = generation_jobs.store.start(
        account_id=account_id, key=f"consistency-merge:{context['project']['id']}:{uuid4().hex}",
        kind="consistency_stage", title="一致性结果合并", project_id=context['project']['id'],
        resource_id=context['outline']['id'], request={"parent_job_id": generation_jobs.current_job_id()},
        operation=merge_operation)
    mark_consistency_plan("stage3", "running", merge_job.id)
    try:
        merge_report = ConsistencyReport.model_validate(await generation_jobs.store.wait(merge_job))
        issues = merge_consistency_issues(merge_report.issues) or issues
        limitations.extend(merge_report.limitations)
    except Exception:
        logger.exception("一致性结果合并智能体失败，保留程序合并候选")
        limitations.append("结果合并智能体失败，已保留程序合并候选。")

    verdict = "drifted" if issues else comparison.verdict
    draft = ConsistencyReport(verdict=verdict, summary=comparison.summary,
                              issues=issues, limitations=limitations[:12])
    mark_consistency_plan("stage3", "completed", merge_job.id)
    mark_consistency_plan("stage4", "running")
    emit_generation_event("status", message=f"第四阶段：由验证智能体逐条校对 {len(issues)} 条候选问题…")
    try:
        verify_scope = build_consistency_scope(
            context, context["selected_chapters"], include_content=False,
            text=json.dumps([issue.model_dump(mode="json") for issue in issues], ensure_ascii=False, default=str),
            basis_issues=issues)
    except ConsistencyContextError as exc:
        raise HTTPException(422, str(exc))
    verify_context = {
        **verify_scope, "selected_chapters": [],
        "issues_to_verify": [compact_issue(issue) for issue in issues],
        "scope_notes": [*verify_scope["scope_notes"], *limitations, "只验证 candidate issues，不新增事实。"],
    }

    async def verify_operation():
        return await generate(agents.CONSISTENCY_VERIFY, verify_context,
                              WritingInput(model=payload.model, instruction=payload.instruction))

    verify_job = generation_jobs.store.start(
        account_id=account_id, key=f"consistency-verify:{context['project']['id']}:{uuid4().hex}",
        kind="consistency_stage", title="一致性逐条验证", project_id=context['project']['id'],
        resource_id=context['outline']['id'], request={"parent_job_id": generation_jobs.current_job_id()},
        operation=verify_operation)
    mark_consistency_plan("stage4", "running", verify_job.id)
    try:
        verified = ConsistencyReport.model_validate(await generation_jobs.store.wait(verify_job))
        draft = ConsistencyReport(verdict=verified.verdict, summary=verified.summary,
                                  issues=verified.issues, limitations=verified.limitations[:12])
    except Exception:
        logger.exception("一致性逐条验证智能体失败，退回程序校验")
        limitations.append("逐条验证智能体失败，已退回程序校验。")
        draft = ConsistencyReport(verdict=verdict, summary=comparison.summary,
                                  issues=issues, limitations=limitations[:12])
    final, references = validate_report(draft, context)
    mark_consistency_plan("stage4", "completed", verify_job.id)
    return final, references, len(chunks)


@router.post("/projects/{project_id}/consistency", response_model=ConsistencyReceipt, summary="核对所选章节的一致性")
async def check_consistency(project_id: RowId, payload: ConsistencyRequest, user: CurrentAccount,
                            engine: Database, *, auto=False, discover=True, incremental=False, book=False):
    if not auto and not book:
        payload = await run_in_threadpool(resolve_outline, engine, project_id, payload)
    await run_in_threadpool(require_selection, engine, project_id, payload, user.id,
                            enforce_body_limit=not (auto or book))
    emit_generation_event("status", message=(
        "正在通过 MCP 读取全书全部已写章节、各卷大纲与人物档案…" if book
        else ("正在通过 MCP 读取该大纲全部已写章节、大纲与人物档案…" if auto
              else "正在通过 MCP 读取所选章节、大纲与人物档案…")))
    if book:
        context = await load_context(book_consistency_context, project_id, payload, auto)
    else:
        context = await load_context(consistency_context, project_id, payload, auto)
    if incremental:
        context["scope_notes"][0] = (
            "自动增量核对范围为本次变更章节及其相邻章节；其他章节沿用上次成功核对结论。")
    # 别名用于新角色去重（正文里「陈哥」不该再建一个角色）。
    alias_map = await run_in_threadpool(alias_db.aliases_by_character, engine, project_id)
    context["character_aliases"] = [alias for values in alias_map.values() for alias in values]
    # 先跑一次全书体检，把形式问题作为已知项传给核对，避免两边重复劳动。
    health = await compute_health(engine, project_id)
    context["known_health_issues"] = [
        {"chapter": row.get("chapter"), "kind": row.get("kind"),
         "detail": str(row.get("detail") or "")[:200]}
        for row in health.get("findings") or [] if row.get("level") in {"fix", "advise"}][:10]
    if context["known_health_issues"]:
        context.setdefault("scope_notes", []).append(
            f"本次已先跑全书体检，{len(context['known_health_issues'])} 条形式问题作为已知项传入；"
            "核对不必重复上报这些形式问题，只有它们直接导致语义偏移时才引用。")
        emit_generation_event("status", message=f"已把 {len(context['known_health_issues'])} 条体检结论作为已知项传给核对。")
    volume_ids = sorted({row["volume_id"] for row in context["selected_chapters"] if row["volume_id"] is not None})
    context["foreshadows"] = await run_in_threadpool(
        foreshadow_db.list_for_chapters, engine, project_id, payload.chapter_ids, volume_ids)
    # 伏笔回收的双重核对：回收章节在范围内、预埋章节在范围外时，额外读取预埋章节。
    pairs = payoff_pairs(context["foreshadows"], payload.chapter_ids)
    context["payoff_pairs"] = pairs
    context["payoff_chapters"] = await load_context(payoff_chapters, project_id, pairs) if pairs else []
    if context["payoff_chapters"]:
        numbers = "、".join(str(row["chapter_number"]) for row in context["payoff_chapters"])
        context["scope_notes"] = [*context["scope_notes"],
            f"本次所选章节包含伏笔回收，已额外读取预埋章节（第 {numbers} 章）做双重核对；"
            "辅助章节只用于比对伏笔前后是否一致，不据此单独判定其他偏移。"]
        emit_generation_event("status", message=f"已读取 {len(context['payoff_chapters'])} 章预埋正文，用于伏笔回收的双重核对。")
    materials = [dict(kind=kind, record_id=record_id, label=reference_label(kind, row, context))
                 for (kind, record_id), row in reference_records(context).items() if kind != "chapter"]
    emit_generation_event("status", message=f"已读取大纲 v{context['outline']['version_no']}、{len(context['volumes'])} 卷、"
        f"{len(context['characters'])} 份人物档案、{len(context['character_relationships'])} 份关系档案及相关设定，正在逐项对照原文…")
    checked_at = datetime.now(timezone.utc).isoformat()
    chunk_count = len(split_consistency_chunks(context["selected_chapters"]))
    if len(context["selected_chapters"]) > STAGED_CHAPTER_LIMIT or chunk_count > 1:
        report, references, chunk_count = await staged_consistency(context, payload, user.id)
    else:
        try:
            simple_scope = build_consistency_scope(context, context["selected_chapters"], include_content=True)
        except ConsistencyContextError as exc:
            raise HTTPException(422, str(exc))
        simple_scope["selected_chapters"] = context["selected_chapters"]
        report = await generate(agents.CONSISTENCY, simple_scope, payload)
        emit_generation_event("status", message="核对完成，正在校验章节原文及对照依据…")
        report, references = validate_report(report, context)
    # 自动完整核对不再重跑实体发现：新角色/势力/杂记已由正文生成后的单章阶段处理。
    entity_result = (await discover_new_entities(engine, project_id, user, context, payload.model)
                     if discover else {"auto_approved": 0, "pending": 0})
    values = report.model_dump()
    values["limitations"] = list(dict.fromkeys([*context["scope_notes"], *report.limitations]))[:20]
    return ConsistencyReceipt(**values, project_id=project_id, outline_id=payload.outline_id,
        outline_version=context["outline"]["version_no"], checked_at=checked_at,
        chapters=[dict(chapter_id=row["id"], chapter_number=row["chapter_number"], title=row["title"])
                  for row in context["selected_chapters"]], references=references, reference_materials=materials,
        chapter_fingerprints={str(row["id"]): chapter_fingerprint(row) for row in context["selected_chapters"]},
        entity_auto_approved=entity_result.get("auto_approved", 0),
        entity_pending=entity_result.get("pending", 0))


@router.post("/projects/{project_id}/consistency/tasks", status_code=202, summary="后台核对所选章节的一致性")
async def start_consistency(project_id: RowId, payload: ConsistencyRequest, user: CurrentAccount, engine: Database):
    payload = await run_in_threadpool(resolve_outline, engine, project_id, payload)
    await run_in_threadpool(require_selection, engine, project_id, payload, user.id)
    selection = {**payload.model_dump(), "chapter_ids": sorted(payload.chapter_ids)}
    signature = hashlib.sha256(json.dumps(selection, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    async def operation():
        report = await check_consistency(project_id, payload, user, engine)
        report.job_id = job.id
        await run_in_threadpool(
            consistency_approval_db.save_issues, engine, user.id, project_id, job.id,
            [issue.model_dump(mode="json") for issue in report.issues])
        return report

    job = generation_jobs.store.start(
        account_id=user.id, key=f"consistency:{project_id}:{signature}", kind="consistency",
        title=f"一致性核对 · {len(payload.chapter_ids)} 章", project_id=project_id, resource_id=payload.outline_id,
        request={"selection": selection,
                 "children_plan": consistency_plan_entries(chapter_ids=payload.chapter_ids)},
        operation=operation)
    return job.summary()


def written_chapter_rows(engine, project_id: int) -> list[dict]:
    """项目当前所有已有正文的章节，按全书章号排序。"""
    chapter = tables["novel_chapter"]
    with engine.connect() as connection:
        rows = connection.execute(select(
            chapter.c.id, chapter.c.project_id, chapter.c.volume_id, chapter.c.chapter_number,
            chapter.c.title, chapter.c.summary, chapter.c.content, chapter.c.status,
        ).where(chapter.c.project_id == project_id).order_by(chapter.c.chapter_number)).mappings().all()
    return [dict(row) for row in rows if (row["content"] or "").strip()]


def book_coverage_snapshot(chapters, baseline_result=None) -> dict:
    """对照书级 baseline 的章节指纹，并沿章节实体索引传播跨章/跨卷依赖失效。"""
    baseline = baseline_result or {}
    fingerprints = baseline.get("chapter_fingerprints") or {}
    entity_index = baseline.get("chapter_entities") or {}
    rows = []
    changed = []
    for chapter in sorted((row for row in chapters if (row.get("content") or "").strip()),
                          key=lambda row: row["chapter_number"]):
        state = "never"
        if fingerprints and str(chapter["id"]) in fingerprints:
            state = "current" if fingerprints[str(chapter["id"])] == chapter_fingerprint(chapter) else "stale"
        rows.append({"chapter_id": int(chapter["id"]), "chapter_number": int(chapter["chapter_number"]),
                     "title": chapter.get("title") or "", "state": state, "stale_reason": None})
        if state == "stale":
            changed.append({"chapter_id": int(chapter["id"]), "chapter_number": int(chapter["chapter_number"])})

    for row in rows:
        if row["state"] != "current":
            continue
        entities = set(entity_index.get(str(row["chapter_id"])) or [])
        if not entities:
            continue
        for source in changed:
            if row["chapter_number"] <= source["chapter_number"]:
                continue
            source_entities = set(entity_index.get(str(source["chapter_id"])) or [])
            shared = sorted(entities & source_entities)
            if not shared:
                continue
            row["state"] = "stale"
            row["stale_reason"] = (f"依赖第 {source['chapter_number']} 章变化的实体"
                                   f"（{'、'.join(shared[:5])}）")
            break

    stale = [row["chapter_number"] for row in rows if row["state"] == "stale"]
    never = [row["chapter_number"] for row in rows if row["state"] == "never"]
    current = sum(1 for row in rows if row["state"] == "current")
    stale_reasons = {str(row["chapter_number"]): row.get("stale_reason") or "章节内容或元数据在书级核对后发生变化"
                     for row in rows if row["state"] == "stale"}
    dependent = [row["chapter_number"] for row in rows
                 if row["state"] == "stale" and row.get("stale_reason")]
    return {
        "total": len(rows), "current": current, "stale": len(stale), "never": len(never),
        "chapters": rows, "stale_chapter_numbers": stale, "never_chapter_numbers": never,
        "current_chapter_numbers": [row["chapter_number"] for row in rows if row["state"] == "current"],
        "stale_reasons": stale_reasons,
        "dependency_stale_chapter_numbers": dependent,
        "baseline_entity_index_available": bool(entity_index),
    }


def book_consistency_state(engine, project_id: int) -> dict:
    latest = job_db.latest_book_result(engine, project_id)
    chapters = written_chapter_rows(engine, project_id)
    result = (latest or {}).get("result") if latest else None
    coverage = book_coverage_snapshot(chapters, result)
    issues = (result or {}).get("issues") or []
    checked_at = (latest or {}).get("checked_at")
    if hasattr(checked_at, "isoformat"):
        checked_at = checked_at.isoformat()
    return {
        "project_id": project_id,
        "available": bool(latest),
        "baseline": {
            "job_id": (latest or {}).get("job_id"),
            "checked_at": checked_at,
            "chapter_count": len((result or {}).get("chapters") or []),
            "audited_chapter_ids": (result or {}).get("audited_chapter_ids") or [],
            "auto_scope": (result or {}).get("auto_scope"),
            "issue_count": len(issues),
            "major_count": sum(1 for issue in issues if issue.get("severity") == "major"),
        } if latest else None,
        "coverage": coverage,
        "issues": issues,
    }


def book_coverage_matrix(engine, project_id: int) -> dict:
    """Volume -> chapter current/stale/never matrix for the book-level UI."""
    latest = job_db.latest_book_result(engine, project_id)
    chapters = written_chapter_rows(engine, project_id)
    result = (latest or {}).get("result") if latest else None
    coverage = book_coverage_snapshot(chapters, result)
    states = {int(row["chapter_id"]): row for row in coverage["chapters"]}
    volume_ids = sorted({int(row["volume_id"]) for row in chapters if row.get("volume_id") is not None})
    volume_rows = {}
    if volume_ids:
        volume = tables["novel_outline_volume"]
        with engine.connect() as connection:
            volume_rows = {int(row["id"]): dict(row) for row in connection.execute(select(
                volume.c.id, volume.c.volume_number, volume.c.title,
                volume.c.outline_id).where(volume.c.id.in_(volume_ids))).mappings().all()}
    grouped = {}
    for chapter in chapters:
        key = int(chapter["volume_id"]) if chapter.get("volume_id") is not None else None
        row = states.get(int(chapter["id"]))
        if row is None:
            continue
        grouped.setdefault(key, []).append({**row, "volume_id": key,
                                             "stale_reason": row.get("stale_reason")})
    volumes = []
    for volume_id, rows in grouped.items():
        if volume_id is None:
            continue
        meta = volume_rows.get(volume_id, {})
        volumes.append({"volume_id": volume_id, "volume_number": meta.get("volume_number"),
                        "title": meta.get("title") or "未命名分卷",
                        "outline_id": meta.get("outline_id"),
                        "chapters": sorted(rows, key=lambda row: row["chapter_number"])})
    volumes.sort(key=lambda item: (item.get("volume_number") or 10 ** 6, item["volume_id"]))
    unassigned = sorted(grouped.get(None) or [], key=lambda row: row["chapter_number"])
    if unassigned:
        volumes.append({"volume_id": None, "volume_number": None, "title": "未分卷", "chapters": unassigned})
    return {"project_id": int(project_id), "available": bool(latest),
            "baseline": {"job_id": (latest or {}).get("job_id"),
                         "checked_at": (latest or {}).get("checked_at").isoformat()
                         if latest and hasattr(latest.get("checked_at"), "isoformat")
                         else (latest or {}).get("checked_at"),
                         "audit_mode": (result or {}).get("audit_mode")} if latest else None,
            "coverage": coverage, "volumes": volumes}


def _json_list(value):
    if isinstance(value, list):
        return value
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


def _book_plan_row(row) -> dict | None:
    if row is None:
        return None
    values = dict(row)
    values["required_end_phrases"] = _json_list(values.get("required_end_phrases"))
    values["forbidden_end_phrases"] = _json_list(values.get("forbidden_end_phrases"))
    return values


def latest_book_plan(engine, project_id: int) -> dict | None:
    with engine.connect() as connection:
        row = connection.execute(text(
            "SELECT id, project_id, version_no, end_condition, required_end_phrases, "
            "forbidden_end_phrases, created_at, updated_at FROM novel_book_plan "
            "WHERE project_id = :project_id ORDER BY version_no DESC LIMIT 1"),
            {"project_id": project_id}).mappings().first()
    return _book_plan_row(row)


def save_book_plan(engine, project_id: int, payload: dict) -> dict:
    with transaction(engine) as connection:
        version = connection.execute(text(
            "SELECT COALESCE(MAX(version_no), 0) + 1 FROM novel_book_plan WHERE project_id = :project_id"),
            {"project_id": project_id}).scalar_one()
        result = connection.execute(text(
            "INSERT INTO novel_book_plan (project_id, version_no, end_condition, "
            "required_end_phrases, forbidden_end_phrases) VALUES (:project_id, :version_no, "
            ":end_condition, :required_end_phrases, :forbidden_end_phrases)"), {
                "project_id": project_id, "version_no": version,
                "end_condition": payload.get("end_condition") or "",
                "required_end_phrases": json.dumps(payload.get("required_end_phrases") or [], ensure_ascii=False),
                "forbidden_end_phrases": json.dumps(payload.get("forbidden_end_phrases") or [], ensure_ascii=False),
            })
        row = connection.execute(text(
            "SELECT id, project_id, version_no, end_condition, required_end_phrases, "
            "forbidden_end_phrases, created_at, updated_at FROM novel_book_plan WHERE id = :id"),
            {"id": result.lastrowid}).mappings().first()
    return _book_plan_row(row)


def completion_readiness(engine, project_id: int, state: dict | None = None) -> dict:
    """完本门禁：书级基线必须覆盖当前正文，且没有未处理的 major 一致性问题。"""
    state = state or book_consistency_state(engine, project_id)
    blockers = []
    canon_fix = []
    chapter = tables["novel_chapter"]
    with engine.connect() as connection:
        rows = connection.execute(select(chapter.c.chapter_number, chapter.c.content).where(
            chapter.c.project_id == project_id).order_by(chapter.c.chapter_number)).mappings().all()
    if not rows:
        blockers.append("还没有章节正文")
    else:
        missing = [int(row["chapter_number"]) for row in rows if not (row["content"] or "").strip()]
        if missing:
            blockers.append(f"还有 {len(missing)} 章没有正文（第 {'、'.join(map(str, missing[:10]))} 章）")
    if not state.get("available"):
        blockers.append("尚无全书一致性基线，请先运行全书一致性核对")
    else:
        coverage = state.get("coverage") or {}
        stale = coverage.get("stale_chapter_numbers") or []
        never = coverage.get("never_chapter_numbers") or []
        if stale:
            blockers.append(f"第 {'、'.join(map(str, stale[:12]))} 章在书级核对后发生变化，需重新核对")
        if never:
            blockers.append(f"第 {'、'.join(map(str, never[:12]))} 章尚未纳入书级核对")
        major = int((state.get("baseline") or {}).get("major_count") or 0)
        if consistency_issue_db.issue_count(engine, project_id):
            unresolved_major = consistency_issue_db.blocking_major_count(engine, project_id)
            if unresolved_major:
                blockers.append(f"仍有 {unresolved_major} 条未解决或未豁免的 major 一致性问题")
        elif major:
            # Legacy baselines written before the issue lifecycle table existed.
            blockers.append(f"仍有 {major} 条必须处理的一致性结论")
        from api.canon_ledger import canon_health
        canon = canon_health(engine, project_id)
        canon_fix = [row for row in canon.get("findings") or [] if row.get("level") == "fix"]
        if canon_fix:
            blockers.append(f"正典确定性规则有 {len(canon_fix)} 条必须处理问题：" +
                            "、".join(dict.fromkeys(str(row.get("title") or row.get("rule_id"))
                                                     for row in canon_fix)))
    plan = latest_book_plan(engine, project_id)
    written = [row for row in rows if (row.get("content") or "").strip()]
    if plan and written:
        final = written[-1]
        final_text = final.get("content") or ""
        missing_phrases = [phrase for phrase in plan.get("required_end_phrases") or []
                           if phrase not in final_text]
        if missing_phrases:
            blockers.append("终章缺少蓝图必需短语：" + "、".join(missing_phrases[:10]))
        forbidden = [phrase for phrase in plan.get("forbidden_end_phrases") or []
                     if phrase in final_text]
        if forbidden:
            blockers.append(f"终章出现蓝图禁入短语：{'、'.join(forbidden[:10])}")
    return {"ready": not blockers, "blockers": blockers,
            "baseline_job_id": (state.get("baseline") or {}).get("job_id"),
            "coverage": state.get("coverage"),
            "major_count": (state.get("baseline") or {}).get("major_count", 0),
            "canon_fix_count": len(canon_fix),
            "book_plan_version": (plan or {}).get("version_no")}


@router.get("/projects/{project_id}/consistency/book", summary="读取全书一致性基线与覆盖")
async def get_book_consistency(project_id: RowId, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    await generation_jobs.store.flush()
    data = await run_in_threadpool(book_consistency_state, engine, project_id)
    data["completion"] = await run_in_threadpool(completion_readiness, engine, project_id, data)
    return data


@router.get("/projects/{project_id}/consistency/coverage", summary="读取卷→章节覆盖矩阵")
async def get_book_coverage(project_id: RowId, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    await generation_jobs.store.flush()
    return await run_in_threadpool(book_coverage_matrix, engine, project_id)


@router.get("/projects/{project_id}/book-plan", response_model=BookPlanReceipt | None,
            summary="读取最新全书蓝图（完结条件与终章短语约束）")
async def get_book_plan(project_id: RowId, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    return await run_in_threadpool(latest_book_plan, engine, project_id)


@router.post("/projects/{project_id}/book-plan", status_code=201, response_model=BookPlanReceipt,
             summary="创建新版全书蓝图")
async def create_book_plan(project_id: RowId, payload: BookPlanRequest, user: CurrentAccount,
                           engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    return await run_in_threadpool(save_book_plan, engine, project_id, payload.model_dump())


@router.post("/projects/{project_id}/consistency/book/tasks", status_code=202,
             summary="后台发起全书一致性核对")
async def start_book_consistency(project_id: RowId, payload: WritingInput, user: CurrentAccount,
                                 engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    chapters = await run_in_threadpool(written_chapter_rows, engine, project_id)
    if not chapters:
        raise HTTPException(409, "这本小说还没有已写正文的章节，无法发起全书一致性核对")
    outline_id = await run_in_threadpool(latest_outline_id, engine, project_id)
    if outline_id is None:
        raise HTTPException(409, "这本小说还没有大纲，请先生成大纲再核对")
    chapter_ids = [int(row["id"]) for row in chapters]
    request_context = {"book_scope": True, "outline_id": outline_id,
                       "chapter_ids": chapter_ids, "model": payload.model,
                       "instruction": payload.instruction, "thinking": payload.thinking}

    async def operation():
        # 在任务真正运行时重读章节，避免发起后又有正文保存。
        current = await run_in_threadpool(written_chapter_rows, engine, project_id)
        if not current:
            raise HTTPException(409, "这本小说还没有已写正文的章节，无法完成全书一致性核对")
        current_ids = [int(row["id"]) for row in current]
        current_outline = await run_in_threadpool(latest_outline_id, engine, project_id)
        if current_outline is None:
            raise HTTPException(409, "这本小说还没有大纲，请先生成大纲再核对")
        previous = await run_in_threadpool(job_db.latest_book_result, engine, project_id)
        scope = ConsistencyRequest.model_construct(
            outline_id=current_outline, chapter_ids=current_ids, model=payload.model,
            instruction=payload.instruction, thinking=payload.thinking)
        report = await check_consistency(
            project_id, scope, user, engine, auto=True, discover=False, book=True)
        from api.canon_ledger import chapter_entity_index
        entity_index = await run_in_threadpool(chapter_entity_index, engine, project_id)
        previous_job_id = (previous or {}).get("job_id")
        report = report.model_copy(update={
            "auto_scope": "book", "audited_chapter_ids": current_ids,
            "baseline_job_id": previous_job_id, "chapter_entities": entity_index})
        report.job_id = job.id
        await run_in_threadpool(
            consistency_approval_db.save_issues, engine, user.id, project_id, job.id,
            [issue.model_dump(mode="json") for issue in report.issues])
        await run_in_threadpool(
            consistency_issue_db.sync_book_issues, engine, project_id, job.id,
            [issue.model_dump(mode="json") for issue in report.issues])
        return report

    job = generation_jobs.store.start(
        account_id=user.id, key=f"consistency:book:{project_id}", kind="consistency",
        title=f"全书一致性核对 · {len(chapter_ids)} 章", project_id=project_id, resource_id=project_id,
        request=request_context, operation=operation)
    return job.summary()


@router.post("/projects/{project_id}/consistency/book/final/tasks", status_code=202,
             summary="后台发起全书最终一致性核对（两轮独立采样）")
async def start_final_book_consistency(project_id: RowId, payload: WritingInput, user: CurrentAccount,
                                       engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    chapters = await run_in_threadpool(written_chapter_rows, engine, project_id)
    if not chapters:
        raise HTTPException(409, "这本小说还没有已写正文的章节，无法发起全书最终一致性核对")
    outline_id = await run_in_threadpool(latest_outline_id, engine, project_id)
    if outline_id is None:
        raise HTTPException(409, "这本小说还没有大纲，请先生成大纲再核对")
    chapter_ids = [int(row["id"]) for row in chapters]
    request_context = {"book_scope": True, "final": True, "outline_id": outline_id,
                       "chapter_ids": chapter_ids, "model": payload.model,
                       "instruction": payload.instruction, "thinking": payload.thinking}

    async def operation():
        current = await run_in_threadpool(written_chapter_rows, engine, project_id)
        if not current:
            raise HTTPException(409, "这本小说还没有已写正文的章节，无法完成全书最终一致性核对")
        current_ids = [int(row["id"]) for row in current]
        current_outline = await run_in_threadpool(latest_outline_id, engine, project_id)
        if current_outline is None:
            raise HTTPException(409, "这本小说还没有大纲，请先生成大纲再核对")
        previous = await run_in_threadpool(job_db.latest_book_result, engine, project_id)
        scope = ConsistencyRequest.model_construct(
            outline_id=current_outline, chapter_ids=current_ids, model=payload.model,
            instruction=payload.instruction, thinking=payload.thinking)
        reports = []
        for pass_number in range(2):
            emit_generation_event("status", message=f"最终核对待第 {pass_number + 1}/2 轮独立复核…")
            reports.append(await check_consistency(
                project_id, scope, user, engine, auto=True, discover=False, book=True))
        report = merge_final_book_reports(reports)
        from api.canon_ledger import chapter_entity_index
        entity_index = await run_in_threadpool(chapter_entity_index, engine, project_id)
        report = report.model_copy(update={
            "auto_scope": "book", "audit_mode": "final", "audit_passes": 2,
            "audited_chapter_ids": current_ids,
            "baseline_job_id": (previous or {}).get("job_id"),
            "chapter_entities": entity_index})
        report.job_id = job.id
        issues = [issue.model_dump(mode="json") for issue in report.issues]
        await run_in_threadpool(
            consistency_approval_db.save_issues, engine, user.id, project_id, job.id, issues)
        await run_in_threadpool(
            consistency_issue_db.sync_book_issues, engine, project_id, job.id, issues)
        return report

    job = generation_jobs.store.start(
        account_id=user.id, key=f"consistency:book:final:{project_id}", kind="consistency",
        title=f"全书最终一致性核对 · {len(chapter_ids)} 章", project_id=project_id,
        resource_id=project_id, request=request_context, operation=operation)
    return job.summary()


def active_auto_consistency(project_id: int, outline_id: int):
    for job in generation_jobs.store.jobs.values():
        if (job.kind == "consistency" and job.project_id == int(project_id)
                and str(job.resource_id) == str(outline_id)
                and job.status not in {"completed", "failed"}
                and isinstance(job.request, dict) and job.request.get("auto")):
            return job
    return None


async def _start_auto_consistency_job(project_id: int, chapter_id: int, user: CurrentAccount,
                                      engine: Database, *, force_full=False, plan=None):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    if plan is None:
        plan = await run_in_threadpool(
            auto_consistency_plan, engine, project_id, chapter_id, force_full=force_full)
    if plan is None:
        return None
    outline_id, chapter_ids = plan["outline_id"], plan["scope_chapter_ids"]
    baseline = plan.get("baseline")
    baseline_result = baseline["result"] if baseline else None
    baseline_job_id = baseline["job_id"] if baseline else None
    payload = ConsistencyRequest.model_construct(
        outline_id=outline_id, chapter_ids=chapter_ids, model=None, instruction="", thinking=None)

    async def operation():
        try:
            report = await check_consistency(
                project_id, payload, user, engine, auto=True, discover=False,
                incremental=plan["mode"] == "incremental")
            if plan["mode"] == "incremental":
                report = merge_incremental_auto_report(
                    report, baseline_result, chapter_ids, plan["chapter_ids"], baseline_job_id)
            else:
                report = report.model_copy(update={
                    "auto_scope": "full", "audited_chapter_ids": chapter_ids, "baseline_job_id": None})
            report.job_id = job.id
            await run_in_threadpool(
                consistency_approval_db.save_issues, engine, user.id, project_id, job.id,
                [issue.model_dump(mode="json") for issue in report.issues])
            pending = AUTO_CONSISTENCY_PENDING.pop((int(project_id), int(outline_id)), None)
            if pending:
                try:
                    await _start_auto_consistency_job(
                        project_id, pending["chapter_id"], pending["user"], pending["engine"],
                        force_full=True)
                except Exception:
                    logger.exception("自动一致性补跑任务发起失败：项目=%s，大纲=%s", project_id, outline_id)
            return report
        except Exception:
            logger.exception("自动一致性核对失败：项目=%s，大纲=%s，模式=%s",
                             project_id, outline_id, plan["mode"])
            raise

    job = generation_jobs.store.start(
        account_id=user.id, key=f"consistency:auto:{project_id}:{uuid4().hex}", kind="consistency",
        title=(f"自动一致性核对 · {len(chapter_ids)} 章" if plan["mode"] == "full"
               else f"自动一致性增量核对 · {len(chapter_ids)} 章"),
        project_id=project_id, resource_id=outline_id,
        request={"auto_created": True, "auto": True, "trigger_chapter_id": chapter_id,
                 "outline_id": outline_id, "outline_chapter_ids": plan["chapter_ids"],
                 "chapter_ids": chapter_ids, "auto_mode": plan["mode"],
                 "baseline_job_id": baseline_job_id,
                 "children_plan": consistency_plan_entries(chapter_ids=chapter_ids)},
        operation=operation)
    return job


async def start_auto_consistency(project_id: int, chapter_id: int, user: CurrentAccount, engine: Database,
                                 *, force_full=False):
    """正文保存后自动发起：覆盖触发章节所属大纲下全部已写章节，不等待用户选择。"""
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    outline_id, chapter_ids = await run_in_threadpool(
        auto_consistency_scope, engine, project_id, chapter_id)
    if outline_id is None or not chapter_ids:
        return None
    active = active_auto_consistency(project_id, outline_id)
    if active is not None:
        AUTO_CONSISTENCY_PENDING[(int(project_id), int(outline_id))] = {
            "chapter_id": chapter_id, "user": user, "engine": engine,
        }
        return active
    AUTO_CONSISTENCY_PENDING.pop((int(project_id), int(outline_id)), None)
    return await _start_auto_consistency_job(
        project_id, chapter_id, user, engine, force_full=force_full)


def current_world_id(engine, project_id):
    world = tables["novel_world"]
    with transaction(engine) as connection:
        return connection.scalar(select(world.c.id).where(
            world.c.project_id == project_id, world.c.is_current.is_(True)).limit(1))


def approve_entity(engine, project_id, review):
    """把待审核角色/势力写入正式表；同名已存在时复用现有记录。"""
    details = review.get("details") or {}
    chapter = tables["novel_chapter"]
    with transaction(engine) as connection:
        source = response_row(get_row(connection, chapter, review["chapter_id"]),
                              legacy_json_columns(connection, chapter.name))
        world_id = connection.scalar(select(tables["novel_world"].c.id).where(
            tables["novel_world"].c.project_id == project_id,
            tables["novel_world"].c.is_current.is_(True)).limit(1))
        if not world_id:
            raise HTTPException(409, "当前小说没有可用的当前世界观")
        if review["entity_type"] == "faction":
            faction = tables["novel_faction"]
            existing = connection.scalar(select(faction.c.id).where(
                faction.c.world_id == world_id, faction.c.name == review["name"]).limit(1))
            if existing:
                return {"entity_id": int(existing), "entity_type": "faction", "reused": True}
            entity_id = insert_row(connection, faction, world_id=world_id, name=review["name"],
                faction_type=(details.get("faction_type") or "")[:120],
                alignment=(details.get("alignment") or "")[:20],
                behavior=(details.get("behavior") or "")[:16],
                summary=(details.get("summary") or "正文新登场势力")[:4000],
                goal=(details.get("goal") or "")[:4000],
                leader=(details.get("leader") or "")[:160],
                territory=(details.get("territory") or "")[:300],
                strengths=(details.get("strengths") or "")[:4000],
                weaknesses=(details.get("weaknesses") or "")[:4000],
                relationships=(details.get("relationships") or "")[:4000])
            return {"entity_id": int(entity_id), "entity_type": "faction", "reused": False}
        if review["entity_type"] != "character":
            raise HTTPException(422, "未知的实体类型")
        character = tables["novel_character"]
        existing = connection.scalar(select(character.c.id).where(
            character.c.project_id == project_id, character.c.name == review["name"]).limit(1))
        if existing:
            return {"entity_id": int(existing), "entity_type": "character", "reused": True}
        faction_name = (details.get("faction_name") or "").strip()
        faction_id = None
        if faction_name:
            faction = tables["novel_faction"]
            faction_id = connection.scalar(select(faction.c.id).where(
                faction.c.world_id == world_id, faction.c.name == faction_name).limit(1))
        entity_id = insert_row(connection, character,
            project_id=project_id, faction_id=faction_id, name=review["name"],
            role=(details.get("role") or "新登场角色")[:80],
            summary=(details.get("summary") or "正文中新登场的角色")[:4000],
            personality=(details.get("personality") or "")[:4000],
            background=(details.get("background") or "")[:4000],
            goal=(details.get("goal") or "")[:4000],
            motivation=(details.get("motivation") or "")[:4000],
            weakness=(details.get("weakness") or "")[:4000],
            character_arc=(details.get("character_arc") or "")[:4000],
            abilities=(details.get("abilities") or "")[:4000],
            first_appearance_chapter=source["chapter_number"], status="active")
        if source.get("volume_id"):
            cast = tables["novel_volume_character"]
            existing_cast = connection.scalar(select(cast.c.id).where(
                cast.c.volume_id == source["volume_id"], cast.c.character_id == entity_id).limit(1))
            if existing_cast is None:
                insert_row(connection, cast, volume_id=source["volume_id"], character_id=entity_id,
                           scenes=f"正文第 {source['chapter_number']} 章新登场：{review['name']}")
        return {"entity_id": int(entity_id), "entity_type": "character", "reused": False}


def auto_approve_pending(engine, account_id: int, project_id: int) -> tuple[int, int]:
    """把已通过证据校验的新角色/势力直接写入正式档案，保留审核记录。"""
    reviews = review_db.list_reviews(engine, account_id, project_id, "pending")
    approved = 0
    for review in reviews:
        try:
            result = approve_entity(engine, project_id, review)
            review_db.mark_review(engine, account_id, project_id, review["id"],
                                  "approved", result["entity_id"])
            approved += 1
        except Exception:
            logger.warning("自动写入新角色/势力失败，保留待审核：%s", review.get("name"), exc_info=True)
    return approved, len(reviews) - approved


@router.get("/projects/{project_id}/entity-reviews", summary="查询正文新角色/势力待审核记录")
async def list_entity_reviews(project_id: RowId, user: CurrentAccount, engine: Database,
                              status: str = Query(default="pending")):
    if status not in {"pending", "approved", "replaced", "rejected"}:
        raise HTTPException(422, "审核状态不支持")
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    items = await run_in_threadpool(review_db.list_reviews, engine, user.id, project_id, status)
    characters, factions = tables["novel_character"], tables["novel_faction"]
    world_id = await run_in_threadpool(current_world_id, engine, project_id)
    with transaction(engine) as connection:
        character_rows = connection.execute(select(characters.c.id, characters.c.name, characters.c.role).where(
            characters.c.project_id == project_id).order_by(characters.c.name)).mappings().all()
        faction_rows = connection.execute(select(factions.c.id, factions.c.name, factions.c.faction_type).where(
            factions.c.world_id == world_id).order_by(factions.c.name)).mappings().all() if world_id else []
    return {"items": items,
            "characters": [dict(row) for row in character_rows],
            "factions": [dict(row) for row in faction_rows]}


@router.post("/projects/{project_id}/entity-reviews/{review_id}/approve", summary="审核通过并写入角色/势力表")
async def approve_entity_review(project_id: RowId, review_id: int, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    review = await run_in_threadpool(review_db.get_review, engine, user.id, project_id, review_id)
    if review is None or review["status"] != "pending":
        raise HTTPException(404, "待审核记录不存在或已处理")
    result = await run_in_threadpool(approve_entity, engine, project_id, review)
    await run_in_threadpool(review_db.mark_review, engine, user.id, project_id, review_id,
                            "approved", result["entity_id"])
    return {**result, "review_id": review_id, "name": review["name"]}


@router.post("/projects/{project_id}/entity-reviews/{review_id}/reject", summary="拒绝新角色/势力")
async def reject_entity_review(project_id: RowId, review_id: int, user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    ok = await run_in_threadpool(review_db.mark_review, engine, user.id, project_id, review_id, "rejected")
    if not ok:
        raise HTTPException(404, "待审核记录不存在或已处理")
    return {"rejected": True, "review_id": review_id}


@router.post("/projects/{project_id}/entity-reviews/{review_id}/replace/tasks", status_code=202,
             summary="用现有角色/势力重写对应章节")
async def replace_entity_review(project_id: RowId, review_id: int, payload: ExistingEntityRequest,
                                user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    review = await run_in_threadpool(review_db.get_review, engine, user.id, project_id, review_id)
    if review is None or review["status"] != "pending":
        raise HTTPException(404, "待审核记录不存在或已处理")
    if review["entity_type"] == "character":
        target = tables["novel_character"]
        with transaction(engine) as connection:
            existing = connection.execute(select(target.c.name).where(
                target.c.id == payload.existing_id, target.c.project_id == project_id)).scalar()
    else:
        target = tables["novel_faction"]
        world_id = await run_in_threadpool(current_world_id, engine, project_id)
        with transaction(engine) as connection:
            existing = connection.execute(select(target.c.name).where(
                target.c.id == payload.existing_id, target.c.world_id == world_id)).scalar()
    if not existing:
        raise HTTPException(404, "所选现有角色/势力不存在或不属于当前小说")
    chapter_id = review["chapter_id"]
    label = "角色" if review["entity_type"] == "character" else "势力"
    with transaction(engine) as connection:
        chapter_number = connection.scalar(select(tables["novel_chapter"].c.chapter_number).where(
            tables["novel_chapter"].c.id == chapter_id))
    async def operation():
        context = await load_context(chapter_context, chapter_id, False, True)
        chapter = context["chapter"]
        instruction = (
            f"把第 {chapter['chapter_number']} 章正文中新出现的{label}“{review['name']}”统一替换为现有{label}“{existing}”。"
            "同步修正称呼、所属关系、成员、动作和描述；保留原章节的情节、视角、人物目标和结果，不新增其他设定。"
            "只输出完整正文，不要解释。")
        emit_generation_event("status", message=f"正在用现有{label}“{existing}”重写第 {chapter['chapter_number']} 章…")
        artifact = await generate(agents.DRAFT_REWRITE, context, WritingInput(
            instruction=instruction, model=payload.model))
        receipt = await run_in_threadpool(save_rewritten_draft, engine, chapter_id,
                                          artifact.content, chapter, ())
        await run_in_threadpool(review_db.mark_review, engine, user.id, project_id, review_id,
                                "replaced", payload.existing_id)
        return receipt
    job = generation_jobs.store.start(
        account_id=user.id, key=f"entity-replace:{review_id}:{payload.existing_id}", kind="draft",
        title=f"{label}替换 · 第 {chapter_number} 章", project_id=project_id, resource_id=chapter_id,
        operation=operation)
    return job.summary()


def report_issue(project_id, job_id, issue_index, account_id):
    job = generation_jobs.store.owned(job_id, account_id)
    if job.kind != "consistency" or job.project_id != project_id or job.status != "completed" or not job.result:
        raise HTTPException(404, "一致性核对报告不存在或尚未完成")
    issues = job.result["issues"]
    if not 0 <= issue_index < len(issues):
        raise HTTPException(404, "修复意见不存在")
    return job.result, issues[issue_index]


def require_editable_issue(issue):
    if issue.get("repair_status") in {"running", "completed"}:
        raise HTTPException(409, "该意见已采纳，请查看修复进度；修复后如需继续调整，请重新核对")


@router.patch("/projects/{project_id}/consistency/{job_id}/issues/{issue_index}", summary="保存编辑后的修复意见")
async def edit_suggestion(project_id: RowId, job_id: str, issue_index: int, payload: ConsistencySuggestion,
                          user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    _, issue = report_issue(project_id, job_id, issue_index, user.id)
    require_editable_issue(issue)
    issue["suggestion"] = payload.suggestion
    return issue


@router.post("/projects/{project_id}/consistency/{job_id}/issues/{issue_index}/repair/plan",
             summary="查看修复范围与人工确认要求")
async def repair_plan(project_id: RowId, job_id: str, issue_index: int,
                      user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    _, issue = report_issue(project_id, job_id, issue_index, user.id)
    scope = repair_scope(issue)
    return {"project_id": project_id, "job_id": job_id, "issue_index": issue_index,
            "scope": scope, "requires_confirmation": scope == "global",
            "title": issue.get("title"), "severity": issue.get("severity"),
            "category": issue.get("category"), "basis": issue.get("basis"),
            "evidence": issue.get("evidence"), "suggestion": issue.get("suggestion"),
            "note": ("这是全局设定/项目/大纲修复：请先人工确认方案，再以 confirm_global=true 采纳；"
                     "当前接口不会自动修改正文。") if scope == "global" else
                    "这是局部文本修复，可按现有流程采纳。"}


def validate_repair_chapters(engine, project_id, report, account_id, lock=False, connection=None,
                             chapter_ids=None, allow_stale=False):
    """Validate only chapters touched by the selected issue, not the whole check snapshot.

    返回 (章节行, 已变化章节号)；allow_stale=True 时不因正文变化拒绝，只把变化章号带回去提示。
    """
    if connection is None:
        require_resource(engine, "novel_project", project_id, account_id)
        with transaction(engine) as connection:
            return validate_repair_chapters(engine, project_id, report, account_id, lock, connection,
                                            chapter_ids=chapter_ids, allow_stale=allow_stale)
    relation = tables["novel_chapter"]
    json_columns = legacy_json_columns(connection, relation.name)
    wanted = {int(value) for value in chapter_ids} if chapter_ids is not None else None
    rows, stale = [], []
    for entry in sorted(report["chapters"], key=lambda row: row["chapter_id"]):
        if wanted is not None and int(entry["chapter_id"]) not in wanted:
            continue
        row = response_row(get_row(connection, relation, entry["chapter_id"], lock=lock), json_columns)
        if row["project_id"] != project_id:
            raise HTTPException(404, "对应章节不存在或不属于当前小说")
        if report.get("chapter_fingerprints", {}).get(str(row["id"])) != chapter_fingerprint(row):
            if not allow_stale:
                raise HTTPException(409, "核对后章节已发生变化或报告缺少正文快照，请重新核对后采纳修复意见")
            stale.append(row["chapter_number"])
        rows.append(row)
    return rows, stale


def save_repairs(engine, project_id, report, generated, account_id, chapter_ids=None, allow_stale=False):
    require_resource(engine, "novel_project", project_id, account_id)
    with transaction(engine) as connection:
        # Lock and validate every source before writing, so multi-chapter repairs
        # either all save or leave every chapter unchanged.
        rows, _ = validate_repair_chapters(engine, project_id, report, account_id, True, connection,
                                        chapter_ids=chapter_ids, allow_stale=allow_stale)
        relation = tables["novel_chapter"]
        json_columns = legacy_json_columns(connection, relation.name)
        completed, fingerprints = [], {}
        for row in rows:
            if row["id"] not in generated:
                continue
            content = generated[row["id"]]
            count = sum(not letter.isspace() for letter in content)
            replace_progress(connection, row, content, ())
            values = storage_values(dict(content=content, word_count=count, status="draft"), json_columns)
            connection.execute(update(relation).where(relation.c.id == row["id"]).values(**values))
            completed.append(dict(chapter_id=row["id"], chapter_number=row["chapter_number"], title=row["title"], word_count=count))
            fingerprints[str(row["id"])] = chapter_fingerprint({**row, "content": content, "status": "draft"})
    return dict(project_id=project_id, completed_count=len(completed), chapters=completed), fingerprints


async def repair_issue(engine, project_id, report, approved, user, model=None, allow_stale=False):
    targets = {entry["chapter_id"] for entry in approved["evidence"]}
    _, stale = await run_in_threadpool(validate_repair_chapters, engine, project_id, report, user.id,
                                       allow_stale=allow_stale)
    payload = ConsistencyRequest(outline_id=report["outline_id"], chapter_ids=[row["chapter_id"] for row in report["chapters"]])
    emit_generation_event("status", message="正在读取核对范围的正文与档案，按采纳的意见修复…")
    context = await load_context(consistency_context, project_id, payload)
    if not allow_stale:
        for row in context["selected_chapters"]:
            if report["chapter_fingerprints"].get(str(row["id"])) != chapter_fingerprint(row):
                raise HTTPException(409, "核对后正文发生变化，请重新核对")
    chapters = {row["id"]: row for row in context["selected_chapters"]}
    references = reference_records(context)
    basis = approved["basis"]
    source = references.get((basis["kind"], basis["record_id"]), {}).get(basis["field"])
    if (any(not _quote_in(chapters[entry["chapter_id"]]["content"], entry["quote"])
            for entry in approved["evidence"])
            or not isinstance(source, str) or not _quote_in(source, basis["quote"])):
        if not allow_stale:
            raise HTTPException(409, "该意见的正文或档案依据已变化，请重新核对后修复")
        # 强制修复：原文引文可能已被改掉，按当前正文定位同类问题，禁止把旧引文当事实。
        approved = {**approved, "suggestion": (approved.get("suggestion") or "") +
                    "\n（注意：核对时的原文或设定依据已经变化，请以当前正文为准定位问题，不要照抄旧引文。）"}
    generated = {}
    for row in context["selected_chapters"]:
        if row["id"] not in targets:
            continue
        emit_generation_event("status", message=f"正在修复第 {row["chapter_number"]} 章…")
        artifact = await generate(agents.CONSISTENCY_REPAIR, {**context, "chapter": row, "approved_fix": approved},
                                  WritingInput(model=model))
        generated[row["id"]] = artifact.content
    emit_generation_event("status", message="修复完成，正在校验并保存对应章节…")
    receipt, fingerprints = await run_in_threadpool(
        save_repairs, engine, project_id, report, generated, user.id, allow_stale=allow_stale)
    if stale:
        numbers = "、".join(str(number) for number in sorted(set(stale)))
        receipt["warning"] = (f"第 {numbers} 章在核对后已修改，本次按当前正文修复，请复核改动；建议再核对一次。")
    return receipt, fingerprints


@router.post("/projects/{project_id}/consistency/{job_id}/repairs/tasks", status_code=202,
             summary="批量采纳修复意见并后台修复对应章节")
async def start_bulk_repair(project_id: RowId, job_id: str, payload: ConsistencyRepairRequest,
                            user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    report, _ = report_issue(project_id, job_id, 0, user.id)
    issues = report["issues"]
    indexes = sorted(set(payload.issue_indexes))
    if any(index < 0 or index >= len(issues) for index in indexes):
        raise HTTPException(404, "修复意见不存在")
    targets = set()
    for index in indexes:
        require_editable_issue(issues[index])
        targets.update(entry["chapter_id"] for entry in issues[index]["evidence"])
    if any(repair_scope(issues[index]) == "global" for index in indexes) and not payload.confirm_global:
        raise HTTPException(409, "该批修复包含全局设定/正典问题；请先查看对应 repair/plan 并显式传入 confirm_global=true")
    rows, _ = await run_in_threadpool(validate_repair_chapters, engine, project_id, report, user.id,
                                            allow_stale=payload.allow_stale)
    if any(len(row["content"]) > 30000 for row in rows if row["id"] in targets):
        raise HTTPException(422, "对应章节超过单次修复上限 30000 字符，请精简后重新核对")
    repair_report = deepcopy(report)
    job_ref = {}

    async def operation():
        completed, results = {}, []
        async with repair_lock(project_id):
            current_report, _ = report_issue(project_id, job_id, indexes[0], user.id)
            repair_snapshot = deepcopy(current_report)
            for index in indexes:
                issue = current_report["issues"][index]
                approved = {key: value for key, value in issue.items() if not key.startswith("repair_")}
                try:
                    receipt, fingerprints = await repair_issue(
                        engine, project_id, repair_snapshot, approved, user, payload.model, allow_stale=payload.allow_stale)
                except Exception as exc:
                    issue["repair_status"] = "failed"
                    try:
                        await run_in_threadpool(consistency_approval_db.set_status,
                                                engine, user.id, job_id, index, "pending")
                    except Exception:
                        logger.exception("修复失败后恢复审批状态失败：核对任务=%s，问题=%s", job_id, index)
                    results.append({"issue_index": index, "status": "failed",
                                    "message": exc.detail if isinstance(exc, HTTPException) else "修复过程异常"})
                    continue
                issue["repair_status"] = "completed"
                issue["repair_job_id"] = job_ref["job"].id
                try:
                    await run_in_threadpool(consistency_approval_db.set_status,
                                            engine, user.id, job_id, index, "approved")
                except Exception:
                    logger.exception("修复成功后更新审批状态失败：核对任务=%s，问题=%s", job_id, index)
                # 后续问题和后续采纳都以本次修复后的正文为新的核对快照。
                repair_snapshot["chapter_fingerprints"].update(fingerprints)
                current_report["chapter_fingerprints"].update(fingerprints)
                for row in receipt["chapters"]:
                    completed[row["chapter_id"]] = row
                results.append({"issue_index": index, "status": "completed", "chapters": receipt["chapters"]})
        return {"project_id": project_id, "completed_count": len(completed),
                "chapters": list(completed.values()), "issues": results,
                "failed_count": sum(1 for row in results if row["status"] == "failed")}

    signature = hashlib.sha256(json.dumps(indexes).encode()).hexdigest()[:16]
    job = generation_jobs.store.start(
        account_id=user.id, key=f"consistency-repairs:{job_id}:{signature}", kind="consistency_repair",
        title=f"一致性修复 · {len(indexes)} 个问题", project_id=project_id,
        resource_id=issues[indexes[0]]["evidence"][0]["chapter_id"], operation=operation)
    job_ref["job"] = job
    for index in indexes:
        issues[index].update(repair_job_id=job.id, repair_status="running")
    return job.summary()


@router.post("/projects/{project_id}/consistency/{job_id}/issues/{issue_index}/repair/tasks", status_code=202,
             summary="采纳修复意见并后台修复对应章节")
async def start_repair(project_id: RowId, job_id: str, issue_index: int, payload: ConsistencySuggestion,
                       user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    report, issue = report_issue(project_id, job_id, issue_index, user.id)
    if issue.get("repair_status") == "running" and issue["suggestion"] == payload.suggestion:
        return generation_jobs.store.owned(issue["repair_job_id"], user.id).summary()
    require_editable_issue(issue)
    if repair_scope(issue) == "global" and not payload.confirm_global:
        raise HTTPException(409, "该修复涉及全局设定/正典问题；请先查看 repair/plan 并显式传入 confirm_global=true")
    targets = {entry["chapter_id"] for entry in issue["evidence"]}
    rows, _ = await run_in_threadpool(validate_repair_chapters, engine, project_id, report, user.id,
                                            allow_stale=payload.allow_stale)
    if any(len(row["content"]) > 30000 for row in rows if row["id"] in targets):
        raise HTTPException(422, "对应章节超过单次修复上限 30000 字符，请精简后重新核对")
    # Recheck after database IO, before mutating the process-local report.
    require_editable_issue(issue)
    repair_report = deepcopy(report)
    approved = {key: value for key, value in issue.items() if not key.startswith("repair_")}
    approved["suggestion"] = payload.suggestion

    async def operation():
        async with repair_lock(project_id):
            current_report, current_issue = report_issue(project_id, job_id, issue_index, user.id)
            current_approved = {key: value for key, value in current_issue.items() if not key.startswith("repair_")}
            current_approved["suggestion"] = payload.suggestion
            repair_snapshot = deepcopy(current_report)
            try:
                receipt, fingerprints = await repair_issue(
                    engine, project_id, repair_snapshot, current_approved, user, payload.model, allow_stale=payload.allow_stale)
            except Exception:
                current_issue["repair_status"] = "failed"
                try:
                    await run_in_threadpool(consistency_approval_db.set_status,
                                            engine, user.id, job_id, issue_index, "pending")
                except Exception:
                    logger.exception("修复失败后恢复审批状态失败：核对任务=%s，问题=%s", job_id, issue_index)
                raise
            current_issue["repair_status"] = "completed"
            current_issue["repair_job_id"] = generation_jobs.current_job_id()
            try:
                await run_in_threadpool(consistency_approval_db.set_status,
                                        engine, user.id, job_id, issue_index, "approved")
            except Exception:
                logger.exception("修复成功后更新审批状态失败：核对任务=%s，问题=%s", job_id, issue_index)
            # 之后的采纳读取这里更新的最新快照。
            current_report["chapter_fingerprints"].update(fingerprints)
            return receipt

    repair = generation_jobs.store.start(account_id=user.id, key=f"consistency-repair:{job_id}:{issue_index}",
        kind="consistency_repair", title=f"一致性修复 · {issue['title']}", project_id=project_id,
        resource_id=issue["evidence"][0]["chapter_id"], operation=operation)
    issue.update(suggestion=payload.suggestion, repair_job_id=repair.id, repair_status="running")
    return repair.summary()
