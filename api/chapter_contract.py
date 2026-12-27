"""Derive a chapter contract from existing plan, cast, progress and foreshadows.

This is the P0 contract layer: no schema change, no invented facts. Missing
fields are explicitly marked so the author and the conformance agent can tell
the difference between a plan and a guess.
"""

from __future__ import annotations

import json
import re

from sqlalchemy import select

from api.chapter_shape import hook_label, opening_label
from api.novel_tables import tables
from db.chapter_characters import chapter_character
from db.character_progress import character_progress
from db.foreshadow_chapters import foreshadow_chapter
from db.foreshadows import foreshadow


def _short(value, limit=1200):
    if value is None:
        return ""
    value = str(value).strip()
    return value if len(value) <= limit else value[:limit].rstrip() + "…"


def _events(summary: str) -> list[str]:
    pieces = re.split(r"[\n；;。]+", summary or "")
    result = []
    for piece in pieces:
        piece = piece.strip(" \t，,、")
        if len(piece) >= 4 and piece not in result:
            result.append(_short(piece, 300))
    return result[:6]


def planned_contract(theme: str, previous: str = "", next: str = "") -> dict:
    """章节规划阶段立即写入的最小契约，不依赖第二次模型调用。"""
    theme = _short(theme, 2000)
    return {
        "previous": _short(previous, 2000),
        "current": theme,
        "next": _short(next, 2000),
        "goal": theme,
        "prefilled": True,
    }


def _plan(row) -> dict:
    value = row.get("plan") if row else None
    if isinstance(value, dict):
        return value
    if isinstance(value, (str, bytes, bytearray)) and value:
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def build_chapter_contract(engine, project_id: int, chapter_id: int) -> dict:
    chapter_table, volume_table = tables["novel_chapter"], tables["novel_outline_volume"]
    project_table, character_table = tables["novel_project"], tables["novel_character"]
    with engine.connect() as connection:
        project = connection.execute(select(project_table).where(
            project_table.c.id == project_id)).mappings().first()
        chapter = connection.execute(select(chapter_table).where(
            chapter_table.c.id == chapter_id, chapter_table.c.project_id == project_id)).mappings().first()
        if chapter is None:
            raise ValueError("章节不存在或不属于当前小说")
        chapter = dict(chapter)
        chapter_plan = _plan(chapter)
        plan_contract = chapter_plan.get("contract") if isinstance(
            chapter_plan.get("contract"), dict) else {}
        volume = None
        if chapter.get("volume_id"):
            row = connection.execute(select(volume_table).where(
                volume_table.c.id == chapter["volume_id"])).mappings().first()
            volume = dict(row) if row else None
        cast = [dict(row) for row in connection.execute(
            select(character_table.c.id, character_table.c.name, character_table.c.role,
                   character_table.c.goal, character_table.c.abilities)
            .select_from(chapter_character.join(
                character_table, chapter_character.c.character_id == character_table.c.id))
            .where(chapter_character.c.chapter_id == chapter_id)).mappings()]
        foreshadow_rows = [dict(row) for row in connection.execute(
            select(foreshadow.c.id, foreshadow.c.title, foreshadow.c.status, foreshadow.c.summary)
            .select_from(foreshadow.join(
                foreshadow_chapter, foreshadow_chapter.c.foreshadow_id == foreshadow.c.id))
            .where(foreshadow_chapter.c.chapter_id == chapter_id)).mappings()]
        previous = connection.execute(select(chapter_table).where(
            chapter_table.c.project_id == project_id,
            chapter_table.c.chapter_number < chapter["chapter_number"])
            .order_by(chapter_table.c.chapter_number.desc()).limit(1)).mappings().first()
        previous = dict(previous) if previous else None
        next_row = connection.execute(select(chapter_table).where(
            chapter_table.c.project_id == project_id,
            chapter_table.c.chapter_number > chapter["chapter_number"])
            .order_by(chapter_table.c.chapter_number.asc()).limit(1)).mappings().first()
        next_row = dict(next_row) if next_row else None
        progress_rows = [dict(row) for row in connection.execute(
            select(character_progress.c.character_id, character_progress.c.current_state,
                   character_progress.c.actions, chapter_table.c.chapter_number)
            .select_from(character_progress.join(
                chapter_table, character_progress.c.chapter_id == chapter_table.c.id))
            .where(character_progress.c.project_id == project_id,
                   chapter_table.c.chapter_number < chapter["chapter_number"])
            .order_by(chapter_table.c.chapter_number.desc())).mappings()]
    latest_progress = {}
    for row in progress_rows:
        latest_progress.setdefault(row["character_id"], row)
    cast_ids = {row["id"] for row in cast}
    previous_plan = _plan(previous)
    previous_theme = _short(previous_plan.get("theme") or (previous or {}).get("summary"), 500)
    next_plan = _plan(next_row)
    next_theme = _short(next_plan.get("theme") or (next_row or {}).get("summary"), 500)
    previous_actions = {}
    for item in previous_plan.get("cast") or []:
        name = str((item or {}).get("name") or "").strip()
        action = _short((item or {}).get("action"), 500)
        if name and action:
            previous_actions[name] = action
    current_actions = {}
    for item in chapter_plan.get("cast") or []:
        name = str((item or {}).get("name") or "").strip()
        action = _short((item or {}).get("action"), 500)
        if name and action:
            current_actions[name] = action
    planned_states = {}
    for item in plan_contract.get("entry_state") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        state = _short(item.get("current_state"), 500)
        if name and state:
            planned_states[name] = state
    entry_state = []
    actual_state_count = 0
    for row in cast:
        if row["id"] not in cast_ids:
            continue
        state = _short(latest_progress.get(row["id"], {}).get("current_state"), 500)
        if state:
            actual_state_count += 1
        elif planned_states.get(row["name"]):
            state = planned_states[row["name"]]
        elif previous_actions.get(row["name"]):
            state = f"上一章规划动作：{previous_actions[row['name']]}"
        elif previous_theme:
            state = f"前章未直接出场；上一章规划：{previous_theme}"
        elif current_actions.get(row["name"]):
            state = f"本章首次出场：{current_actions[row['name']]}"
        else:
            state = "本章首次出场，尚无前章进展。"
        entry_state.append({"character_id": row["id"], "name": row["name"],
                            "current_state": state})

    theme = chapter_plan.get("theme") or chapter.get("summary", "")
    limitations = []
    if not theme.strip():
        limitations.append("本章没有章节主题，必须发生事件只能从正文或分卷剧情节点推断。")
    if not cast:
        limitations.append("本章没有分配出场角色，人物状态核对范围为空。")
    if not volume:
        limitations.append("本章未绑定分卷，分卷目标和剧情节点不可用。")
    if not entry_state:
        limitations.append("本章没有可核对的出场角色进入状态。")
    elif actual_state_count == 0:
        limitations.append("人物进入状态来自章节规划，尚无本章之前的正文进展可核对。")
    if not foreshadow_rows:
        limitations.append("本章没有关联伏笔。")
    if not plan_contract:
        limitations.append("本章契约当前由章节规划推导，尚未经过契约师细化。")

    volume_data = {
        "id": volume["id"], "volume_number": volume.get("volume_number"),
        "title": volume.get("title"), "summary": _short(volume.get("summary"), 900),
        "protagonist_goal": _short(volume.get("protagonist_goal"), 700),
        "main_conflict": _short(volume.get("main_conflict"), 600),
        "climax": _short(volume.get("climax"), 500),
        "ending_hook": _short(volume.get("ending_hook"), 500),
    } if volume else None
    contract = {
        "schema_version": 1,
        "chapter_id": chapter["id"],
        "chapter_number": chapter["chapter_number"],
        "title": chapter.get("title", ""),
        "project": {key: project.get(key) for key in
                    ("id", "title", "genre", "setting", "tone", "premise", "protagonist_goal")} if project else None,
        "theme": _short(theme, 300),
        "previous": _short(plan_contract.get("previous") or previous_theme, 1200),
        "current": _short(plan_contract.get("current") or theme, 1200),
        "next": _short(plan_contract.get("next") or next_theme, 1200),
        "goal": _short(plan_contract.get("goal") or theme, 1200),
        "must_events": (plan_contract.get("must_events") or _events(theme))[:10],
        "forbidden_events": (plan_contract.get("forbidden_events") or [])[:10],
        "cast": [{"id": row["id"], "name": row["name"], "role": row["role"],
                  "goal": _short(row.get("goal"), 300)} for row in cast],
        "planner_cast": chapter_plan.get("cast") or [],
        "foreshadows": [{"id": row["id"], "title": row["title"], "status": row["status"],
                          "summary": _short(row.get("summary"), 400)} for row in foreshadow_rows],
        "entry_state": entry_state,
        "exit_state": plan_contract.get("exit_state") or "",
        "must_not_repeat": (plan_contract.get("must_not_repeat") or [])[:10],
        "reader_learns": (plan_contract.get("reader_learns") or [])[:10],
        "emotion_target": plan_contract.get("emotion_target") or "",
        "word_range": {"min": None, "max": None},
        # 规划阶段定下的开篇与钩子形态；未标注时 label 为空，由体检提示补规划。
        "opening": {"type": chapter.get("opening_type") or "",
                    "label": opening_label(chapter.get("opening_type") or "")},
        "hook": {"type": chapter.get("hook_type") or "",
                 "label": hook_label(chapter.get("hook_type") or ""),
                 "strength": int(chapter.get("hook_strength") or 0)},
        "volume": volume_data,
        "previous_chapter": {
            "chapter_number": previous.get("chapter_number"),
            "title": previous.get("title"),
            "summary": _short(previous.get("summary"), 600),
            "ending": _short(previous.get("content", "")[-800:] if previous else "", 800),
        } if previous else None,
        "source": ("planned_contract_prefill" if plan_contract.get("prefilled")
                   else "ai_derived_chapter_contract") if plan_contract else "derived_from_chapter_plan",
        "confirmed": False,
        "limitations": limitations,
    }
    contract["manifest"] = {
        "chapter_chars": len(chapter.get("content") or ""),
        "contract_chars": len(json.dumps(contract, ensure_ascii=False, default=str)),
        "cast_count": len(cast),
        "foreshadow_count": len(foreshadow_rows),
    }
    return contract
