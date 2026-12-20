"""P1 大纲规划：上一卷台账、规划简报与生成后对照。

台账只从已落库的数据里抽取，模型不参与；简报是用户确认过的结构，随大纲任务请求一起持久化。
"""

from __future__ import annotations

import json
import re

from sqlalchemy import delete, func, insert, inspect, select, update

from agents.writing_agents import compact_style_baseline
from api.database import transaction
from api.novel_tables import tables
from api.novel_writing_store import character_name_key
from core.app_logging import get_logger
from db.chapter_characters import chapter_character
from db.character_progress import character_progress
from db.foreshadows import foreshadow
from db.outline_ledger import outline_ledger
from db.outline_plan_draft import outline_plan_draft

logger = get_logger("outline_plan")

TEXT_LIMIT = 600
MAX_CHAPTERS = 15
MAX_FACTS = 30
MAX_PROGRESSION = 4000

_PUNCTUATION = "“”\"'‘’、，。；：！？…—·（）()《》【】[]{}<>-—"


def _clip(value, limit=TEXT_LIMIT) -> str:
    return " ".join(str(value or "").split())[:limit]


def _json_value(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value


def _latest_outline(connection, project_id: int):
    outline = tables["novel_outline"]
    return connection.execute(
        select(outline).where(outline.c.project_id == project_id)
        .order_by(outline.c.version_no.desc(), outline.c.id.desc()).limit(1)
    ).mappings().first()


def build_ledger(engine, project_id: int, volume_number: int) -> dict:
    """抽取"本卷起点"的状态：上一卷成果、代价、未了事项、人物现状与节奏。"""
    volume_number = max(1, int(volume_number or 1))
    with transaction(engine) as connection:
        project = connection.execute(select(tables["novel_project"]).where(
            tables["novel_project"].c.id == project_id)).mappings().one()
        world = connection.execute(select(tables["novel_world"]).where(
            tables["novel_world"].c.project_id == project_id,
            tables["novel_world"].c.is_current.is_(True)).order_by(
            tables["novel_world"].c.id.desc()).limit(1)).mappings().first()
        outline = _latest_outline(connection, project_id)
        volumes = []
        if outline is not None:
            volumes = connection.execute(select(tables["novel_outline_volume"]).where(
                tables["novel_outline_volume"].c.outline_id == outline["id"],
                tables["novel_outline_volume"].c.volume_number < volume_number).order_by(
                tables["novel_outline_volume"].c.volume_number)).mappings().all()
        previous = volumes[-1] if volumes else None
        beats = []
        chapters = []
        if previous is not None:
            beats = connection.execute(select(tables["novel_plot_beat"]).where(
                tables["novel_plot_beat"].c.volume_id == previous["id"]).order_by(
                tables["novel_plot_beat"].c.sort_order)).mappings().all()
            chapters = connection.execute(select(tables["novel_chapter"]).where(
                tables["novel_chapter"].c.volume_id == previous["id"]).order_by(
                tables["novel_chapter"].c.chapter_number)).mappings().all()
        foreshadows = connection.execute(select(foreshadow).where(
            foreshadow.c.project_id == project_id,
            foreshadow.c.status.notin_(("abandoned", "consumed"))).order_by(
            foreshadow.c.id)).mappings().all()
        characters = connection.execute(select(tables["novel_character"]).where(
            tables["novel_character"].c.project_id == project_id).order_by(
            tables["novel_character"].c.id)).mappings().all()
        progress = connection.execute(select(character_progress).where(
            character_progress.c.project_id == project_id).order_by(
            character_progress.c.id.desc())).mappings().all()
        facts = connection.execute(select(tables["novel_fact"]).where(
            tables["novel_fact"].c.project_id == project_id,
            tables["novel_fact"].c.status == "active").order_by(
            tables["novel_fact"].c.id.desc()).limit(MAX_FACTS)).mappings().all()

    chapter_numbers = {row["id"]: row["chapter_number"] for row in chapters}
    latest_progress = {}
    for row in progress:
        latest_progress.setdefault(row["character_id"], row)
    total_words = sum(int(row.get("word_count") or 0) for row in chapters)
    template = _json_value(world.get("template")) if world is not None else None
    style = compact_style_baseline(project.get("style_baseline"))

    def volume_brief(row):
        return {
            "volume_number": row["volume_number"], "title": row["title"],
            "summary": _clip(row.get("summary")), "protagonist_goal": _clip(row.get("protagonist_goal")),
            "main_conflict": _clip(row.get("main_conflict")), "ending_hook": _clip(row.get("ending_hook")),
            "target_word_min": int(row.get("target_word_min") or 0),
            "target_word_max": int(row.get("target_word_max") or 0),
        }

    ledger = {
        "volume_number": volume_number,
        "project": {
            "title": project.get("title"), "genre": project.get("genre"),
            "setting": _clip(project.get("setting")), "tone": _clip(project.get("tone")),
            "target_length": project.get("target_length"),
            "target_word_count": int(project.get("target_word_count") or 0),
            "premise": _clip(project.get("premise")),
            "protagonist_goal": _clip(project.get("protagonist_goal")),
        },
        "style": style,
        "world": None if world is None else {
            "title": world.get("title"), "summary": _clip(world.get("summary")),
            "era": _clip(world.get("era")), "rules": _clip(world.get("rules"), 1200),
            "cultures": _clip(world.get("cultures")),
            "template": None if not isinstance(template, dict) else {
                key: template.get(key) for key in
                ("core_concept", "special_feature", "allowed", "forbidden", "power_core")
                if template.get(key)
            },
        },
        "previous_volumes": [volume_brief(row) for row in volumes],
        "previous_volume": None if previous is None else volume_brief(previous),
        "beats": [{"title": beat["title"], "summary": _clip(beat.get("summary")),
                   "hook": _clip(beat.get("foreshadowing"))} for beat in beats],
        "chapters": [{
            "chapter_number": row["chapter_number"], "title": row.get("title"),
            "summary": _clip(row.get("actual_summary") or row.get("summary")),
            "status": row.get("status"), "words": int(row.get("word_count") or 0),
        } for row in list(chapters)[-MAX_CHAPTERS:]],
        "rhythm": {
            "chapters": len(chapters), "words": total_words,
            "first_chapter": chapters[0]["chapter_number"] if chapters else None,
            "last_chapter": chapters[-1]["chapter_number"] if chapters else None,
        },
        "facts": [{"name": row.get("name"), "category": row.get("category"),
                   "value": _clip(row.get("value")), "first_chapter": row.get("first_chapter")}
                  for row in facts],
        "character_states": [],
        "open_items": [{
            "id": row["id"], "title": row["title"], "category": row.get("category"),
            "status": row.get("status"), "summary": _clip(row.get("summary")),
            "planted_chapter": chapter_numbers.get(row.get("planted_chapter_id")),
        } for row in foreshadows],
        "ending_hook": _clip(previous.get("ending_hook")) if previous is not None else "",
    }
    for row in characters:
        extra = latest_progress.get(row["id"])
        ledger["character_states"].append({
            "id": row["id"], "name": row.get("name"), "role": row.get("role"),
            "status": _clip(row.get("status")), "arc_stage": _clip(row.get("arc_stage")),
            "current_state": _clip(extra.get("current_state")) if extra else "",
            "actions": _clip(extra.get("actions")) if extra else "",
            "chapter_number": chapter_numbers.get(extra.get("chapter_id")) if extra else None,
        })
    return ledger


def compose_brief(*, volume_number: int, direction: dict, skeleton: dict,
                  word_range: tuple[int, int] = (0, 0),
                  must_events: list[str] | None = None,
                  must_not: list[str] | None = None,
                  consume_foreshadow_ids: list[int] | None = None,
                  requirements: dict | None = None,
                  plant: list[dict] | None = None) -> dict:
    """把用户确认的方向与骨架固化成简报；纯函数，不调模型。"""
    stages = []
    for index, stage in enumerate(skeleton.get("stages") or [], 1):
        stages.append({
            "index": int(stage.get("index") or index),
            "goal": _clip(stage.get("goal"), 1000), "obstacle": _clip(stage.get("obstacle"), 1000),
            "result": _clip(stage.get("result"), 1000),
            "payoff": [str(item)[:200] for item in (stage.get("payoff") or [])][:8],
            "hook": _clip(stage.get("hook"), 1000),
        })
    events = must_events if must_events is not None else (direction.get("key_events") or [])
    cleaned_events = [str(item).strip()[:300] for item in events if str(item).strip()][:8]
    cleaned_forbidden = [str(item).strip()[:300] for item in (must_not or []) if str(item).strip()][:8]
    cleaned_plant = []
    for item in (plant or []):
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        cleaned_plant.append({"title": title[:200], "summary": _clip(item.get("summary"), 1000)})
    cast_requirements, faction_requirements = [], []
    if isinstance(requirements, dict):
        for slot in requirements.get("characters") or []:
            if not isinstance(slot, dict) or not str(slot.get("slot") or "").strip():
                continue
            cast_requirements.append({
                "slot": str(slot.get("slot"))[:40],
                "count": max(1, min(4, int(slot.get("count") or 1))),
                "function": _clip(slot.get("function"), 300),
                "faction": _clip(slot.get("faction"), 160),
                "stages": [int(value) for value in (slot.get("stages") or [])][:6],
                "traits": [str(value)[:120] for value in (slot.get("traits") or [])][:6],
            })
        for faction in requirements.get("factions") or []:
            if not isinstance(faction, dict) or not str(faction.get("name") or "").strip():
                continue
            faction_requirements.append({
                "mode": "reuse" if faction.get("mode") == "reuse" else "new",
                "name": str(faction.get("name"))[:160],
                "faction_type": _clip(faction.get("faction_type"), 120),
                "alignment": _clip(faction.get("alignment"), 20),
                "behavior": _clip(faction.get("behavior"), 16),
                "goal": _clip(faction.get("goal"), 500),
                "relation": _clip(faction.get("relation"), 500),
            })
    return {
        "volume_number": int(volume_number),
        "function": _clip(skeleton.get("function") or direction.get("function"), 60),
        "theme": _clip(skeleton.get("theme") or direction.get("headline"), 500),
        "main_conflict": _clip(direction.get("main_conflict"), 1000),
        "opening_strategy": _clip(skeleton.get("opening_strategy"), 300),
        "stages": stages,
        "must_events": cleaned_events,
        "must_not": cleaned_forbidden,
        "must_cast": [],
        "cast_requirements": cast_requirements,
        "faction_requirements": faction_requirements,
        "foreshadow_intent": {
            "consume": [int(item) for item in (consume_foreshadow_ids or [])][:20],
            "plant": cleaned_plant[:10],
        },
        "ending_hook": _clip(direction.get("ending_hook") or skeleton.get("ending_state"), 1000),
        "word_range": [int(word_range[0] or 0), int(word_range[1] or 0)],
    }


def brief_plot_progression(brief: dict | None) -> str:
    if not isinstance(brief, dict):
        return ""
    lines = []
    for stage in brief.get("stages") or []:
        if not isinstance(stage, dict):
            continue
        line = (f"阶段{stage.get('index')}：目标 {stage.get('goal', '')}；"
                f"阻力 {stage.get('obstacle', '')}；结果 {stage.get('result', '')}")
        payoff = "、".join(str(item) for item in (stage.get("payoff") or []))
        if payoff:
            line += f"；需兑现 {payoff}"
        lines.append(line)
    return "\n".join(lines)[:MAX_PROGRESSION]


def normalize_text(value) -> str:
    text = re.sub(r"\s+", "", str(value or ""))
    return text.translate(str.maketrans("", "", _PUNCTUATION))


def validate_outline_brief(artifact, brief: dict | None) -> dict | None:
    """按简报做确定性对照：阶段覆盖、必含事件、违禁项与角色提及。"""
    if not isinstance(brief, dict):
        return None
    beats = [beat for volume in artifact.volumes for beat in volume.beats]
    haystack = "".join(normalize_text(beat.title) + normalize_text(beat.summary) for beat in beats)
    stages = [stage for stage in (brief.get("stages") or []) if isinstance(stage, dict)]
    expected = [int(stage.get("index") or index) for index, stage in enumerate(stages, 1)]
    covered = {int(beat.stage_index) for beat in beats if beat.stage_index}
    missing_stages = [index for index in expected if index not in covered]
    missing_events = [str(event) for event in (brief.get("must_events") or [])
                      if normalize_text(event) and normalize_text(event) not in haystack]
    forbidden_hits = [str(item) for item in (brief.get("must_not") or [])
                      if normalize_text(item) and normalize_text(item) in haystack]
    cast = [item for item in (brief.get("must_cast") or []) if isinstance(item, dict)]
    cast_names = [str(item.get("name") or "").strip() for item in cast]
    cast_names = [name for name in cast_names if name]
    missing_cast = [name for name in cast_names if normalize_text(name) not in haystack]
    faction_names = [str(item.get("name") or "").strip()
                     for item in (brief.get("faction_requirements") or [])
                     if isinstance(item, dict) and str(item.get("name") or "").strip()]
    missing_factions = [name for name in faction_names if normalize_text(name) not in haystack]
    result = {
        "stage_count": len(expected),
        "stage_covered": len([index for index in expected if index in covered]),
        "missing_stages": missing_stages,
        "missing_events": missing_events,
        "forbidden_hits": forbidden_hits,
        "cast_expected": len(cast),
        "missing_cast": missing_cast,
        # 角色没在节点里点名只提示，不触发重试；真正是否接入本卷看 cast_attached。
        "failed": bool(missing_stages or missing_events or forbidden_hits or missing_factions),
    }
    if faction_names:
        result["faction_expected"] = len(faction_names)
        result["missing_factions"] = missing_factions
    return result


def brief_violation_hint(check: dict) -> str:
    parts = []
    if check.get("missing_stages"):
        parts.append("以下阶段没有任何剧情节点：" + "、".join(f"阶段{index}" for index in check["missing_stages"]))
    if check.get("missing_events"):
        parts.append("以下必含事件没有出现在任何节点：" + "；".join(check["missing_events"]))
    if check.get("forbidden_hits"):
        parts.append("出现了明确禁止的内容：" + "；".join(check["forbidden_hits"]))
    return "；".join(parts)


def load_plan_brief(engine, volume_id: int) -> dict:
    volume = tables["novel_outline_volume"]
    with transaction(engine) as connection:
        raw = connection.scalar(select(volume.c.plan_brief).where(volume.c.id == volume_id))
    value = _json_value(raw) if not isinstance(raw, dict) else raw
    return value if isinstance(value, dict) else {}


def expand_cast_slots(requirements) -> list[dict]:
    """把需求单里的 count 展开成逐人槽位，顺序与角色生成顺序一致。"""
    slots = []
    for item in requirements or []:
        if not isinstance(item, dict):
            continue
        slot = str(item.get("slot") or "").strip()
        if not slot:
            continue
        count = max(1, min(4, int(item.get("count") or 1)))
        for _ in range(count):
            slots.append({
                "slot": slot[:40],
                "function": _clip(item.get("function"), 300),
                "faction": _clip(item.get("faction"), 160),
                "stages": [int(value) for value in (item.get("stages") or [])][:6],
                "traits": [str(value)[:120] for value in (item.get("traits") or [])][:6],
            })
    return slots[:8]


def merge_must_cast(slots: list[dict], character_ids: list[int]) -> list[dict]:
    return [{"character_id": int(character_id), "role": slot["slot"],
             "stages": slot.get("stages") or []}
            for character_id, slot in zip(character_ids, slots)]


def update_plan_brief(engine, volume_id: int, **updates) -> dict | None:
    """合并写回分卷简报；旧库没有 plan_brief 列时返回 None。"""
    volume = tables["novel_outline_volume"]
    with transaction(engine) as connection:
        columns = {column["name"] for column in inspect(connection).get_columns(volume.name)}
        if "plan_brief" not in columns:
            return None
        raw = connection.scalar(select(volume.c.plan_brief).where(volume.c.id == volume_id))
        brief = _json_value(raw) if not isinstance(raw, dict) else raw
        if not isinstance(brief, dict):
            return None
        brief.update(updates)
        value = brief if connection.dialect.name == "mysql" else json.dumps(brief, ensure_ascii=False)
        connection.execute(update(volume).where(volume.c.id == volume_id).values(plan_brief=value))
    return brief


def load_ledger_snapshot(engine, project_id: int, volume_number: int) -> dict | None:
    """读取某卷上一次规划时保存的台账快照；没有或表不存在时返回 None。"""
    try:
        with transaction(engine) as connection:
            raw = connection.scalar(select(outline_ledger.c.ledger).where(
                outline_ledger.c.project_id == project_id,
                outline_ledger.c.volume_number == int(volume_number)))
    except Exception as exc:
        logger.warning("读取台账快照失败：异常类型=%s", type(exc).__name__)
        return None
    value = _json_value(raw) if isinstance(raw, str) else raw
    return value if isinstance(value, dict) else None


def save_ledger_snapshot(engine, project_id: int, volume_number: int, ledger: dict) -> bool:
    """按 (项目, 卷号) 覆盖保存台账快照；表不存在时静默跳过。"""
    volume_number = int(volume_number)
    try:
        with transaction(engine) as connection:
            existing = connection.scalar(select(outline_ledger.c.id).where(
                outline_ledger.c.project_id == project_id,
                outline_ledger.c.volume_number == volume_number))
            if existing is None:
                connection.execute(insert(outline_ledger).values(
                    project_id=project_id, volume_number=volume_number, ledger=ledger))
            else:
                connection.execute(update(outline_ledger).where(
                    outline_ledger.c.id == existing).values(ledger=ledger))
    except Exception as exc:
        logger.warning("保存台账快照失败：异常类型=%s", type(exc).__name__)
        return False
    return True


def attach_cast_to_volume(engine, project_id: int, volume_id: int, must_cast) -> list[int]:
    """把预生成的角色接入分卷戏份；只接受当前项目的角色，重复不报错。返回新接入的角色 ID。"""
    rows = []
    for item in must_cast or []:
        if not isinstance(item, dict):
            continue
        try:
            character_id = int(item.get("character_id"))
        except (TypeError, ValueError):
            continue
        scenes = str(item.get("scenes") or "").strip()
        if not scenes:
            role = str(item.get("role") or "角色")[:60]
            stages = "、".join(str(value) for value in (item.get("stages") or [])[:6])
            scenes = f"{role}：本卷出场" + (f"（阶段 {stages}）" if stages else "")
        rows.append((character_id, scenes[:4000]))
    if not rows:
        return []
    attached = []
    with transaction(engine) as connection:
        valid = set(connection.scalars(select(tables["novel_character"].c.id).where(
            tables["novel_character"].c.project_id == project_id)))
        existing = set(connection.scalars(select(tables["novel_volume_character"].c.character_id).where(
            tables["novel_volume_character"].c.volume_id == volume_id)))
        for character_id, scenes in rows:
            if character_id not in valid or character_id in existing:
                continue
            connection.execute(insert(tables["novel_volume_character"]).values(
                volume_id=volume_id, character_id=character_id, scenes=scenes))
            existing.add(character_id)
            attached.append(character_id)
    return attached


def unbound_cast_characters(engine, project_id: int) -> list[dict]:
    """列出项目里完全未使用的配角：没有分卷戏份、没有章节出场、没有正文进展。"""
    character = tables["novel_character"]
    cast = tables["novel_volume_character"]
    with transaction(engine) as connection:
        rows = connection.execute(
            select(character.c.id, character.c.name, character.c.role)
            .outerjoin(cast, cast.c.character_id == character.c.id)
            .outerjoin(chapter_character, chapter_character.c.character_id == character.c.id)
            .outerjoin(character_progress, character_progress.c.character_id == character.c.id)
            .where(character.c.project_id == project_id,
                   cast.c.id.is_(None), chapter_character.c.id.is_(None),
                   character_progress.c.id.is_(None),
                   character.c.role.like("配角%"))
            .order_by(character.c.id)).mappings().all()
    return [{"character_id": row["id"], "name": row["name"], "role": row["role"]} for row in rows]


def match_unbound_cast_slots(unbound: list[dict], slots: list[dict]) -> list[dict | None]:
    """按槽位职能逐个匹配未使用角色；匹配不到的位置返回 None。"""
    unused = list(unbound)
    matched = []
    for slot in slots:
        name = str(slot.get("slot") or "").strip()
        found = next((row for row in unused if name and name in str(row.get("role") or "")), None)
        if found is None:
            matched.append(None)
            continue
        unused.remove(found)
        matched.append({"character_id": int(found["character_id"]), "name": found.get("name", ""),
                        "role": name, "stages": slot.get("stages") or [],
                        "scenes": f"{name}：{slot.get('function') or '本卷出场'}"})
    return matched


def match_unbound_cast(unbound: list[dict], slots: list[dict]) -> list[dict] | None:
    """只有全部槽位都能匹配上时才返回完整复用列表。"""
    matched = match_unbound_cast_slots(unbound, slots)
    return None if any(entry is None for entry in matched) else matched


def cleanup_unbound_cast(engine, project_id: int) -> list[int]:
    """删除完全未使用的预生成配角；有分卷戏份/章节出场/正文进展的不会命中。"""
    rows = unbound_cast_characters(engine, project_id)
    ids = [row["character_id"] for row in rows]
    if not ids:
        return []
    character = tables["novel_character"]
    with transaction(engine) as connection:
        connection.execute(delete(character).where(
            character.c.project_id == project_id, character.c.id.in_(ids)))
    return ids


def outline_plan_metrics(engine, project_id: int) -> dict:
    """规划质量统计：简报覆盖、对照命中、角色接入与重写率（近似）。"""
    volume = tables["novel_outline_volume"]
    outline = tables["novel_outline"]
    with transaction(engine) as connection:
        columns = {column["name"] for column in inspect(connection).get_columns(volume.name)}
        if "plan_brief" not in columns:
            return {"supported": False}
        rows = connection.execute(
            select(volume.c.volume_number, volume.c.plan_brief, outline.c.version_no)
            .select_from(volume.join(outline, volume.c.outline_id == outline.c.id))
            .where(outline.c.project_id == project_id)).mappings().all()
    versions = {}
    metrics = {
        "supported": True, "volumes": len(rows), "distinct_volumes": 0, "rewritten_volumes": 0,
        "rewrite_rate": 0.0, "volumes_with_brief": 0, "checked": 0, "check_pass": 0, "check_fail": 0,
        "stage_expected": 0, "stage_covered": 0, "stage_coverage": None, "missing_events": 0,
        "cast_expected": 0, "cast_attached": 0,
    }
    for row in rows:
        versions.setdefault(int(row["volume_number"]), set()).add(int(row["version_no"]))
        brief = _json_value(row["plan_brief"]) if isinstance(row["plan_brief"], str) else row["plan_brief"]
        if not isinstance(brief, dict) or not brief:
            continue
        metrics["volumes_with_brief"] += 1
        check = brief.get("brief_check")
        if not isinstance(check, dict):
            continue
        metrics["checked"] += 1
        failed = bool(check.get("failed"))
        metrics["check_fail" if failed else "check_pass"] += 1
        metrics["stage_expected"] += int(check.get("stage_count") or 0)
        metrics["stage_covered"] += int(check.get("stage_covered") or 0)
        metrics["missing_events"] += len(check.get("missing_events") or [])
        metrics["cast_expected"] += int(check.get("cast_expected") or 0)
        metrics["cast_attached"] += int(check.get("cast_attached") or 0)
    metrics["distinct_volumes"] = len(versions)
    metrics["rewritten_volumes"] = len([key for key, value in versions.items() if len(value) > 1])
    if metrics["distinct_volumes"]:
        metrics["rewrite_rate"] = round(metrics["rewritten_volumes"] / metrics["distinct_volumes"], 3)
    if metrics["stage_expected"]:
        metrics["stage_coverage"] = round(metrics["stage_covered"] / metrics["stage_expected"], 3)
    return metrics


def load_plan_draft(engine, project_id: int, volume_number: int) -> dict | None:
    """读取规划草稿；表不存在或没有草稿时返回 None。"""
    try:
        with transaction(engine) as connection:
            row = connection.execute(select(
                outline_plan_draft.c.stage, outline_plan_draft.c.state,
                outline_plan_draft.c.updated_at).where(
                outline_plan_draft.c.project_id == project_id,
                outline_plan_draft.c.volume_number == int(volume_number))).mappings().one_or_none()
    except Exception as exc:
        logger.warning("读取规划草稿失败：异常类型=%s", type(exc).__name__)
        return None
    if row is None:
        return None
    state = _json_value(row["state"]) if isinstance(row["state"], str) else row["state"]
    updated = row["updated_at"]
    return {"stage": row["stage"], "state": state if isinstance(state, dict) else {},
            "updated_at": updated.isoformat() if hasattr(updated, "isoformat") else str(updated or "")}


def save_plan_draft(engine, project_id: int, volume_number: int, stage: str, state: dict) -> bool:
    """按 (项目, 卷号) 覆盖保存规划草稿；表不存在时静默跳过。"""
    volume_number = int(volume_number)
    try:
        with transaction(engine) as connection:
            existing = connection.scalar(select(outline_plan_draft.c.id).where(
                outline_plan_draft.c.project_id == project_id,
                outline_plan_draft.c.volume_number == volume_number))
            if existing is None:
                connection.execute(insert(outline_plan_draft).values(
                    project_id=project_id, volume_number=volume_number, stage=stage, state=state))
            else:
                connection.execute(update(outline_plan_draft).where(
                    outline_plan_draft.c.id == existing).values(stage=stage, state=state,
                                                                updated_at=func.current_timestamp()))
    except Exception as exc:
        logger.warning("保存规划草稿失败：异常类型=%s", type(exc).__name__)
        return False
    return True


def delete_plan_draft(engine, project_id: int, volume_number: int) -> bool:
    """删除某卷规划草稿；表不存在时静默跳过。"""
    try:
        with transaction(engine) as connection:
            connection.execute(delete(outline_plan_draft).where(
                outline_plan_draft.c.project_id == project_id,
                outline_plan_draft.c.volume_number == int(volume_number)))
    except Exception as exc:
        logger.warning("删除规划草稿失败：异常类型=%s", type(exc).__name__)
        return False
    return True


def cast_context(engine, project_id: int) -> dict:
    """生成势力/角色时需要的项目、当前世界观与已有势力名单。"""
    with transaction(engine) as connection:
        project = connection.execute(select(tables["novel_project"]).where(
            tables["novel_project"].c.id == project_id)).mappings().one()
        world = connection.execute(select(tables["novel_world"]).where(
            tables["novel_world"].c.project_id == project_id,
            tables["novel_world"].c.is_current.is_(True)).order_by(
            tables["novel_world"].c.id.desc()).limit(1)).mappings().first()
        factions = connection.execute(select(tables["novel_faction"]).where(
            tables["novel_faction"].c.world_id == world["id"]).order_by(
            tables["novel_faction"].c.id)).mappings().all() if world is not None else []
    return {
        "project": {"title": project.get("title"), "genre": project.get("genre"),
                    "setting": _clip(project.get("setting")), "tone": _clip(project.get("tone"))},
        "world": None if world is None else {"title": world.get("title"), "summary": _clip(world.get("summary")),
                                             "rules": _clip(world.get("rules"), 1200)},
        "world_id": None if world is None else world["id"],
        "existing_factions": [{"name": row["name"], "faction_type": row.get("faction_type"),
                               "alignment": row.get("alignment", ""), "behavior": row.get("behavior", ""),
                               "summary": _clip(row.get("summary"))} for row in factions],
    }


def save_cast_factions(engine, world_id: int, needs: list[dict], artifact) -> dict:
    """只保存需求单里声明新建、且尚未存在的势力；按归一化名字去重。"""
    allowed = {character_name_key(item.get("name")) for item in needs if item.get("name")}
    created, skipped = [], []
    with transaction(engine) as connection:
        existing = {character_name_key(name) for name in connection.scalars(
            select(tables["novel_faction"].c.name).where(
                tables["novel_faction"].c.world_id == world_id))}
        for faction in artifact.factions:
            key = character_name_key(faction.name)
            if key not in allowed or key in existing:
                skipped.append(faction.name)
                continue
            values = faction.model_dump()
            values["name"] = values["name"][:160]
            connection.execute(insert(tables["novel_faction"]).values(world_id=world_id, **values))
            existing.add(key)
            created.append(faction.name)
    return {"created": created, "skipped": skipped, "world_id": world_id}
