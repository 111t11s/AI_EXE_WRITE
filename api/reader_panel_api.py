"""项目级读者评审团：六个独立读者角色 + 一个汇总编辑。

评审结果不新写数据库表，而是保存在 task 的 result 中；GET 读取该项目最近一次
成功的 ``reader_panel`` 任务。读者只能阅读角色对应的小说材料，不能修改正文。
"""

import asyncio
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from starlette.concurrency import run_in_threadpool

from agents import reader_panel as readers
from agents.llm_streaming import emit_generation_event
from api import generation_jobs
from api.account_api import CurrentAccount
from api.batch_jobs import run_child
from api.database import transaction
from api.novel_crud_api import Database
from api.novel_writing_api import (all_context_rows, attach_project_facts, chapter_context,
                                   generate, load_context)
from api.ownership import require_readable, require_resource
from api.reader_schemas import (ReaderPanelLatest, ReaderPanelReport, ReaderPanelRequest,
                                ReaderPanelSummary, ReaderReviewItem, ReaderScores, ReaderConsensusIssue)
from db import generation_jobs as job_db
from core.app_logging import get_logger


router = APIRouter(prefix="/writing", tags=["读者评审团"])
logger = get_logger("reader_panel")

CORE_READER_IDS = tuple(readers.READER_ROLES)
READER_GATE_MIN_PASS = 3
READER_GATE_THRESHOLD = 8.0


async def _list_project_chapters(session, project_id):
    return await all_context_rows(session, "chapter", project_id=project_id)


async def _select_chapter_ids(project_id, payload):
    rows = await load_context(_list_project_chapters, project_id)
    by_id = {int(row["id"]): row for row in rows}
    if payload.chapter_ids:
        selected = []
        for chapter_id in payload.chapter_ids:
            row = by_id.get(int(chapter_id))
            if row is None:
                raise HTTPException(404, f"评审章节 {chapter_id} 不存在")
            if not str(row.get("content") or "").strip():
                raise HTTPException(409, f"第 {row.get('chapter_number')} 章还没有正文，不能评审")
            selected.append(row)
        selected.sort(key=lambda row: (int(row.get("chapter_number") or 0), int(row["id"])))
        return [int(row["id"]) for row in selected]
    candidates = [row for row in rows if str(row.get("content") or "").strip()]
    candidates.sort(key=lambda row: (int(row.get("chapter_number") or 0), int(row["id"])))
    selected = candidates[:payload.chapter_limit]
    if not selected:
        raise HTTPException(409, "还没有可评审的正文，请先生成章节正文")
    return [int(row["id"]) for row in selected]


def _safe_project(project):
    return {key: project.get(key) for key in (
        "title", "genre", "setting", "tone", "target_length", "target_word_count",
        "premise", "protagonist_goal", "protagonist_mode") if project.get(key) not in (None, "")}


def _safe_world(world):
    return {key: world.get(key) for key in (
        "title", "summary", "era", "history", "rules", "cultures", "power_system") if world.get(key) not in (None, "")}


def _safe_characters(rows):
    result = []
    for row in rows or []:
        item = {key: row.get(key) for key in (
            "name", "role", "gender", "age", "appearance", "summary", "personality",
            "motivation", "conflict", "background", "abilities", "weakness", "arc_stage",
            "speech_style") if row.get(key) not in (None, "")}
        if item.get("name"):
            result.append(item)
    return result


def _safe_outline(outline):
    return {key: outline.get(key) for key in ("summary", "central_conflict", "themes")
            if outline and outline.get(key) not in (None, "")}


def _safe_volume(volume):
    return {key: volume.get(key) for key in (
        "volume_number", "title", "summary", "protagonist_goal", "main_conflict",
        "climax", "ending_hook", "plot_progression", "target_word_min", "target_word_max")
        if volume and volume.get(key) not in (None, "")}


def _safe_beats(beats):
    return [{key: row.get(key) for key in ("sort_order", "title", "summary", "phase", "target_words")
             if row.get(key) not in (None, "")} for row in (beats or [])[:12]]


def _safe_facts(facts):
    return [{key: row.get(key) for key in ("name", "category", "value", "known", "status")
             if row.get(key) not in (None, "")} for row in (facts or [])[:80]]


def _plain_chapter(context, *, continuity=False):
    chapter = context.get("chapter") or {}
    item = {"chapter_number": int(chapter.get("chapter_number") or 0),
            "title": chapter.get("title") or "",
            "content": chapter.get("content") or ""}
    if continuity:
        plan = chapter.get("plan") or {}
        item["plan_summary"] = chapter.get("summary") or ""
        item["plan_contract"] = plan.get("contract") or {}
        if context.get("previous_chapter"):
            item["previous_chapter"] = context["previous_chapter"]
    return item


async def _load_material(project_id, chapter_ids, engine):
    contexts = []
    for chapter_id in chapter_ids:
        context = await load_context(chapter_context, chapter_id, True)
        if int(context["chapter"].get("project_id") or 0) != int(project_id):
            raise HTTPException(404, f"评审章节 {chapter_id} 不属于当前作品")
        contexts.append(context)
    base = await attach_project_facts(engine, contexts[0])
    chapters = [_plain_chapter(context) for context in contexts]
    continuity_chapters = [_plain_chapter(context, continuity=True) for context in contexts]
    return {
        "project": _safe_project(base.get("project") or {}),
        "world": _safe_world(base.get("world") or {}),
        "characters": _safe_characters(base.get("characters") or []),
        "outline": _safe_outline(base.get("outline") or {}),
        "volume": _safe_volume(base.get("volume") or {}),
        "plot_beats": _safe_beats(base.get("plot_beats") or []),
        "facts": _safe_facts(base.get("facts") or []),
        "chapters": chapters,
        "continuity_chapters": continuity_chapters,
    }


def role_context(material, role_id):
    """角色专属阅读材料；普通读者不会看到大纲、设定档案和章节契约。"""
    project = material.get("project") or {}
    chapters = material.get("chapters") or []
    common = {"book_title": project.get("title") or "", "genre": project.get("genre") or "",
              "chapters": chapters}
    if role_id == "passerby":
        return common
    if role_id == "veteran":
        return {**common, "tone": project.get("tone") or ""}
    if role_id == "character":
        return {**common, "characters": material.get("characters") or []}
    if role_id == "lore":
        return {**common, "world": material.get("world") or {},
                "characters": material.get("characters") or []}
    if role_id == "continuity":
        return {**common, "chapters": material.get("continuity_chapters") or [],
                "world": material.get("world") or {},
                "characters": material.get("characters") or [],
                "facts": material.get("facts") or []}
    if role_id == "editor":
        return {**common, "project": project, "outline": material.get("outline") or {},
                "volume": material.get("volume") or {}, "plot_beats": material.get("plot_beats") or []}
    raise HTTPException(422, f"不支持的读者角色：{role_id}")


def aggregate_context(material, reviews, failed):
    return {
        "book_title": (material.get("project") or {}).get("title") or "",
        "chapter_numbers": [row.get("chapter_number") for row in material.get("chapters") or []],
        "reviews": reviews,
        "failed_readers": failed,
    }


def average_scores(reviews):
    if not reviews:
        return ReaderScores(comprehension=0, opening=0, retention=0, payoff=0, freshness=0)
    fields = tuple(ReaderScores.model_fields)
    return ReaderScores(**{
        key: round(sum(int((row.get("review") or {}).get("scores", {}).get(key) or 0)
                       for row in reviews) / len(reviews), 1)
        for key in fields
    })


def reader_overall_score(review):
    """把一位读者的五个维度取平均，作为流程门禁的“读者评分”。"""
    scores = (review or {}).get("scores") or {}
    values = [float(scores.get(key) or 0) for key in ReaderScores.model_fields]
    return round(sum(values) / len(values), 1) if values else 0.0


def reader_gate_result(report):
    """至少 3 位读者综合评分 >= 8.0 才算正文门禁通过。"""
    scores = []
    for item in (report or {}).get("readers") or []:
        overall = reader_overall_score(item.get("review") or {})
        scores.append({"reader_id": item.get("reader_id"), "reader_name": item.get("reader_name"),
                       "overall": overall, "passed": overall >= READER_GATE_THRESHOLD})
    passed_count = sum(1 for row in scores if row["passed"])
    return {
        "passed": passed_count >= READER_GATE_MIN_PASS,
        "passed_count": passed_count,
        "required_readers": READER_GATE_MIN_PASS,
        "threshold": READER_GATE_THRESHOLD,
        "reader_scores": scores,
        "failed_readers": list((report or {}).get("failed_readers") or []),
    }


def reader_gate_feedback(report, gate):
    """把未通过评审转成给正文重写编辑的具体返工要求。"""
    lines = [
        f"读者评审团未通过：平均分达到 {gate['threshold']} 的读者 {gate['passed_count']}/"
        f"{len(gate['reader_scores']) or 0} 位，至少需要 {gate['required_readers']} 位。"
    ]
    summary = (report or {}).get("summary") or {}
    if summary.get("overall_verdict"):
        lines.append(f"评审总评：{summary['overall_verdict']}")
    for issue in (summary.get("top_issues") or [])[:6]:
        chapter = f"第{issue.get('chapter_number')}章 " if issue.get("chapter_number") else ""
        lines.append(
            f"{issue.get('severity') or 'P1'} {chapter}{issue.get('area') or ''}："
            f"{issue.get('problem') or ''} 建议：{issue.get('suggestion') or ''}")
    for action in (summary.get("priority_actions") or [])[:4]:
        lines.append(f"优先修改：{action}")
    return "\n".join(lines)[:1900]


async def review_chapter_gate(chapter_id, project_id, payload, user, engine):
    """正文门禁专用：只评审当前一章，返回门禁结果和完整读者报告。"""
    request = ReaderPanelRequest(chapter_ids=[chapter_id], model=payload.model,
                                 thinking=getattr(payload, "thinking", None))
    report = await _run_reader_panel(project_id, [chapter_id], request, user, engine)
    return reader_gate_result(report), report


def _fallback_summary(reviews, failed):
    issues = []
    for row in reviews:
        for issue in (row.get("review") or {}).get("issues") or []:
            issues.append({
                "severity": issue.get("severity") or "P2",
                "area": issue.get("area") or "comprehension",
                "chapter_number": int(issue.get("chapter_number") or 0),
                "problem": issue.get("reader_impact") or issue.get("quote") or "读者提出问题",
                "evidence": issue.get("quote") or "",
                "supporting_roles": [row.get("reader_name") or ""],
                "suggestion": issue.get("suggestion") or "建议作者复核",
            })
    issues.sort(key=lambda item: {"P0": 0, "P1": 1, "P2": 2}.get(item.get("severity"), 3))
    actions = []
    for row in reviews:
        for action in (row.get("review") or {}).get("top_suggestions") or []:
            if action not in actions:
                actions.append(action)
    message = "汇总模型未能生成完整判断，以下按读者问题严重程度整理。"
    if failed:
        message += f" 有 {len(failed)} 位读者未完成评审。"
    return ReaderPanelSummary(
        overall_verdict=message,
        top_issues=[ReaderConsensusIssue(**item) for item in issues[:10]],
        top_strengths=[],
        priority_actions=actions[:6],
        reader_disagreements=[],
    )


async def _review_one(role_id, role, material, payload):
    review = await generate(role, role_context(material, role_id), payload)
    return review.model_dump(mode="json")


async def _run_reader_panel(project_id, chapter_ids, payload, user, engine):
    material = await _load_material(project_id, chapter_ids, engine)
    role_ids = payload.reader_ids or list(CORE_READER_IDS)
    emit_generation_event("status", message=f"正在让 {len(role_ids)} 位读者独立阅读…")

    async def one(role_id):
        role = readers.READER_ROLES[role_id]
        try:
            data = await run_child(
                account_id=user.id, kind="reader_review",
                title=f"读者评审 · {role.title}", project_id=project_id, resource_id=project_id,
                extra={"reader_id": role_id},
                operation=lambda: _review_one(role_id, role, material, payload))
            return {"reader_id": role_id, "reader_name": role.title, "review": data}
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            detail = exc.detail if isinstance(exc, HTTPException) else "生成过程异常"
            logger.warning("读者评审失败：读者=%s，错误类型=%s", role_id, type(exc).__name__)
            return {"reader_id": role_id, "reader_name": role.title,
                    "error": str(detail)[:500]}

    results = await asyncio.gather(*(one(role_id) for role_id in role_ids))
    reviews = [row for row in results if row.get("review")]
    failed = [row for row in results if not row.get("review")]
    if not reviews:
        raise HTTPException(502, "读者评审团没有可汇总的评审结果")
    emit_generation_event("status", message=f"读者评审完成：{len(reviews)} 位成功，正在汇总建议…")
    summary_context = aggregate_context(material, reviews, failed)
    try:
        summary = await generate(readers.READER_PANEL_EDITOR, summary_context, payload)
    except Exception as exc:
        logger.warning("读者评审汇总失败，使用兜底汇总：错误类型=%s", type(exc).__name__)
        summary = _fallback_summary(reviews, failed)

    report = ReaderPanelReport(
        report_id=generation_jobs.current_job_id() or uuid4().hex,
        project_id=int(project_id),
        project_title=str((material.get("project") or {}).get("title") or ""),
        chapter_numbers=[int(row.get("chapter_number") or 0) for row in material.get("chapters") or []],
        generated_at=datetime.now(timezone.utc).isoformat(),
        readers=[ReaderReviewItem(**row) for row in reviews],
        failed_readers=[{"reader_id": row["reader_id"], "reader_name": row["reader_name"],
                         "error": row.get("error") or "生成失败"} for row in failed],
        average_scores=average_scores(reviews),
        summary=summary,
    )
    return report.model_dump(mode="json")


@router.post("/projects/{project_id}/reader-panel/tasks", status_code=202,
             summary="发起项目读者评审团")
async def start_reader_panel(project_id: int, payload: ReaderPanelRequest,
                             user: CurrentAccount, engine: Database):
    await run_in_threadpool(require_resource, engine, "novel_project", project_id, user.id)
    chapter_ids = await _select_chapter_ids(project_id, payload)
    return generation_jobs.store.start(
        account_id=user.id, key=f"reader-panel:{project_id}:{uuid4().hex}",
        kind="reader_panel", title="读者评审团",
        project_id=project_id, resource_id=project_id,
        request={"chapter_ids": chapter_ids, "chapter_limit": payload.chapter_limit,
                 "reader_ids": payload.reader_ids, "model": payload.model},
        operation=lambda: _run_reader_panel(project_id, chapter_ids, payload, user, engine),
    ).summary()


@router.get("/projects/{project_id}/reader-panel", response_model=ReaderPanelLatest,
            summary="读取最近一次读者评审团报告")
async def latest_reader_panel(project_id: int, user: CurrentAccount, engine: Database):
    await run_in_threadpool(_require_project_readable, engine, project_id, user)
    latest = await run_in_threadpool(job_db.latest_result, engine, project_id, "reader_panel")
    if not latest or not isinstance(latest.get("result"), dict):
        return {"checked_at": None, "report": None}
    return {
        "checked_at": str(latest.get("checked_at") or ""),
        "report": latest["result"],
    }


def _require_project_readable(engine, project_id, user):
    with transaction(engine) as connection:
        require_readable(connection, "novel_project", project_id, user)
