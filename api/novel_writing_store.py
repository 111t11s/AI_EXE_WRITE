"""Transactional saves for artifacts produced by the writing agents."""

import json
import re
from difflib import SequenceMatcher
from fastapi import HTTPException
from sqlalchemy import func, insert, inspect, select, update
from collections import Counter
from unicodedata import normalize

from api import import_guard
from api.chapter_health import visible_length
from api.novel_crud_api import get_row, response_row, storage_values, tables, transaction
from api.writing_schemas import (ChapterPlanDraft, DraftReceipt, OutlineDraft, OutlineReceipt, ChapterPlanReceipt,
                                 WorldDraft, CharacterProgressReceipt)
from db.connection import legacy_json_columns
from db.accounts import utcnow
from db.character_aliases import character_alias as alias_table
from db.foreshadows import foreshadow as foreshadow_table
from db.foreshadows import normalize_category
from db.chapter_characters import chapter_character
from db.foreshadow_chapters import foreshadow_chapter
from api.writing_schemas import CharacterReceipt
from api.character_profiles import format_profile
from api.character_progress import replace_progress
from api.chapter_contract import planned_contract


CHARACTER_LABELS = {"protagonist": "主角", "important": "重要配角", "supporting": "配角"}


def chapter_title_key(title) -> str:
    """章节标题查重键：去空白/标点、全半角归一、忽略大小写。"""
    return re.sub(r"[\s\W_]+", "", normalize("NFKC", str(title or "")).casefold())


def chapter_theme_key(theme) -> str:
    return re.sub(r"\s+", "", normalize("NFKC", str(theme or "")).casefold())


def _similar_chapter_text(left: str, right: str, threshold: float) -> bool:
    if not left or not right:
        return False
    if left == right:
        return True
    if len(left) >= 4 and (left in right or right in left):
        return True
    return SequenceMatcher(None, left, right).ratio() >= threshold


def chapter_title_problem(title, used_titles) -> str | None:
    key = chapter_title_key(title)
    if not key:
        return "章节标题为空"
    for existing in used_titles or ():
        other = chapter_title_key(existing)
        if _similar_chapter_text(key, other, 0.9):
            return f"章节标题与已有章节重复或高度相似：{existing}"
    return None


def chapter_plan_usage(connection, project_id: int, exclude_number: int | None = None) -> dict:
    """读取本项目已使用的章节标题与主题；可按章号排除正在重规划的章节。"""
    chapter = tables["novel_chapter"]
    query = select(chapter.c.chapter_number, chapter.c.title, chapter.c.plan, chapter.c.summary).where(
        chapter.c.project_id == project_id)
    if exclude_number is not None:
        query = query.where(chapter.c.chapter_number != exclude_number)
    rows = connection.execute(query.order_by(chapter.c.chapter_number.asc())).mappings().all()
    titles, themes = [], []
    for row in rows:
        title = str(row.get("title") or "").strip()
        if title:
            titles.append(title)
        raw = row.get("plan")
        if isinstance(raw, (str, bytes, bytearray)) and raw:
            try:
                raw = json.loads(raw)
            except (TypeError, ValueError):
                raw = {}
        theme = str((raw.get("theme") if isinstance(raw, dict) else "") or row.get("summary") or "").strip()
        if theme:
            themes.append(theme)
    return {"titles": titles, "themes": themes, "recent_themes": themes[-20:]}


def chapter_plan_usage_for_project(engine, project_id: int, exclude_number: int | None = None) -> dict:
    with engine.connect() as connection:
        return chapter_plan_usage(connection, project_id, exclude_number)


def chapter_plan_uniqueness_problem(title, theme, usage: dict) -> str | None:
    problem = chapter_title_problem(title, (usage or {}).get("titles"))
    if problem:
        return problem
    key = chapter_theme_key(theme)
    if not key:
        return None
    for existing in (usage or {}).get("themes") or ():
        other = chapter_theme_key(existing)
        if key == other or SequenceMatcher(None, key, other).ratio() >= 0.9:
            return f"章节主题与已有章节重复或高度相似：{existing[:60]}"
    return None


def character_name_key(name):
    return normalize("NFKC", name).strip().casefold()


def save_characters(engine, project_id, artifact, sources, volume_id=None, legacy_assignments=()):
    """Save new people and per-volume scenes atomically; keep existing profiles."""
    relation = tables["novel_character"]
    with transaction(engine) as connection:
        get_row(connection, tables["novel_project"], project_id, lock=True)
        if any(item.category == "protagonist" for item in artifact.characters):
            existing_lead = connection.scalar(select(relation.c.id).where(
                relation.c.project_id == project_id, relation.c.role.like("主角%")).limit(1))
            if existing_lead is not None:
                raise HTTPException(409, "男女主已生成；后续只能根据大纲添加配角")
        current = tables["novel_world"]
        world_ids = list(connection.scalars(select(current.c.id).where(
            current.c.project_id == project_id, current.c.is_current.is_(True))))
        if world_ids != [sources[0][1]["id"]]:
            raise HTTPException(409, "生成期间当前世界观发生变化，请重新生成角色")
        for table_name, source in sources:
            saved = response_row(get_row(connection, tables[table_name], source["id"], lock=True),
                                 legacy_json_columns(connection, table_name))
            if any(saved.get(key) != value for key, value in source.items() if key not in {"created_at", "updated_at"}):
                raise HTTPException(409, "生成期间世界观、大纲、角色或正文进度发生变化，请重新生成")
        names = {character_name_key(name) for name in connection.scalars(
            select(relation.c.name).where(relation.c.project_id == project_id))}
        new_names = [character_name_key(item.name) for item in artifact.characters]
        alias_seen = {character_name_key(value) for value in connection.scalars(
            select(alias_table.c.alias).where(alias_table.c.project_id == project_id))}
        if len(set(new_names)) != len(new_names):
            raise HTTPException(502, "模型返回了重复角色姓名，请重新生成")
        if names.intersection(new_names):
            raise HTTPException(409, "生成角色与已有角色同名，本批次未保存，请调整要求后重试")
        faction_table = tables["novel_faction"]
        faction_ids = {
            character_name_key(source["name"]): source["id"]
            for table_name, source in sources if table_name == "novel_faction"
        }
        for faction in artifact.new_factions:
            faction_key = character_name_key(faction.name)
            if faction_key not in faction_ids:
                faction_ids[faction_key] = insert_row(connection, faction_table,
                    world_id=sources[0][1]["id"], **faction.model_dump())
        # Existing character names resolve relationship targets; newly saved
        # characters are added to the same map as their IDs are allocated.
        character_ids_by_name = {
            character_name_key(source["name"]): source["id"]
            for table_name, source in sources if table_name == "novel_character"
        }
        ids = []
        assignments = []
        for item in artifact.characters:
            faction_id = faction_ids.get(character_name_key(item.faction_name))
            if faction_id is None:
                raise HTTPException(502, "角色所属势力未能匹配到已保存势力，本批次未保存")
            values = item.model_dump(exclude={"category", "role", "volume_profiles",
                                              "faction_name", "relationships", "aliases"})
            role = item.role
            if item.category == "protagonist":
                lead_label = "男主" if item.gender == "男" else ("女主" if item.gender == "女" else "主角")
                role = f"{lead_label} · {role}"
            character_id = insert_row(connection, relation, project_id=project_id, faction_id=faction_id,
                                  role=f"{CHARACTER_LABELS[item.category]} · {role}",
                                  first_appearance_chapter=None, status="active", **values)
            ids.append(character_id)
            character_ids_by_name[character_name_key(item.name)] = character_id
            # 别名：同项目唯一；与任何角色名/别名重复时跳过，避免把称谓变成新角色。
            for alias in item.aliases:
                label = str(alias or "").strip()[:160]
                key = character_name_key(label)
                if not label or key in names or key in new_names or key in alias_seen:
                    continue
                connection.execute(insert(alias_table).values(
                    project_id=project_id, character_id=character_id, alias=label))
                alias_seen.add(key)
            assignments.extend((profile.volume_id, ids[-1], format_profile(profile, sources)) for profile in item.volume_profiles)
            if volume_id is not None and not item.volume_profiles:
                assignments.append((volume_id, ids[-1], item.summary))
        relationship_table = tables["novel_character_relationship"]
        saved_relationships = set()
        for item in artifact.characters:
            source_id = character_ids_by_name[character_name_key(item.name)]
            for relationship in item.relationships:
                target_id = character_ids_by_name.get(character_name_key(relationship.target_name))
                if target_id is None or source_id == target_id:
                    continue
                edge_key = (source_id, target_id, relationship.relationship_type)
                if edge_key in saved_relationships:
                    continue
                insert_row(connection, relationship_table, source_character_id=source_id,
                    target_character_id=target_id, relationship_type=relationship.relationship_type,
                    description=relationship.description, changed_at_chapter=None)
                saved_relationships.add(edge_key)
        for item in artifact.reused_characters:
            assignments.extend((profile.volume_id, item.character_id, format_profile(profile, sources)) for profile in item.volume_profiles)
            if volume_id is not None and not item.volume_profiles:
                assignments.append((volume_id, item.character_id, item.scenes))
        cast = tables["novel_volume_character"]
        # Materialize explicitly matched legacy history on first reuse, so the
        # original volume remains part of this character's history in later volumes.
        for previous_id, character_id, scenes in legacy_assignments:
            existing = connection.scalar(select(cast.c.id).where(
                cast.c.volume_id == previous_id, cast.c.character_id == character_id))
            if existing is None:
                insert_row(connection, cast, volume_id=previous_id, character_id=character_id, scenes=scenes)
        for assignment_volume_id, character_id, scenes in assignments:
            existing = connection.scalar(select(cast.c.id).where(
                cast.c.volume_id == assignment_volume_id, cast.c.character_id == character_id))
            if existing is None:
                insert_row(connection, cast, volume_id=assignment_volume_id, character_id=character_id, scenes=scenes)
            else:
                connection.execute(update(cast).where(cast.c.id == existing).values(scenes=scenes))
        return CharacterReceipt(project_id=project_id, character_ids=ids,
                                outline_id=next((row["id"] for name, row in sources if name == "novel_outline"), None),
                                counts=dict(Counter(item.category for item in artifact.characters)), volume_id=volume_id,
                                reused_character_ids=[item.character_id for item in artifact.reused_characters],
                                profile_character_ids=list(dict.fromkeys(character_id for _, character_id, _ in assignments)))


def insert_row(connection, relation, **values):
    values = storage_values(values, legacy_json_columns(connection, relation.name))
    return connection.execute(insert(relation).values(**values)).lastrowid


def save_outline(engine, project_id: int, artifact: OutlineDraft, sources=(), volume_number=None,
                 settings: dict | None = None) -> OutlineReceipt:
    project, outline = tables["novel_project"], tables["novel_outline"]
    volume, beat = tables["novel_outline_volume"], tables["novel_plot_beat"]
    settings = settings or {}
    with transaction(engine) as connection:
        get_row(connection, project, project_id, lock=True)
        for table_name, source in sources:
            saved = response_row(get_row(connection, tables[table_name], source["id"], lock=True),
                                 legacy_json_columns(connection, table_name))
            if any(saved.get(key) != value for key, value in source.items() if key not in {"created_at", "updated_at"}):
                raise HTTPException(409, "重写期间原大纲或设定发生变化，请重新重写")
        version = (connection.scalar(select(func.max(outline.c.version_no)).where(outline.c.project_id == project_id)) or 0) + 1
        # 旧库可能还没加 volume_ratio 列：有值且列存在时记住比例，供后续分卷继续使用。
        project_columns = {column["name"] for column in inspect(connection).get_columns(project.name)}
        project_values = {}
        volume_ratio = str(settings.get("volume_ratio") or "").strip()
        if volume_ratio and "volume_ratio" in project_columns:
            project_values["volume_ratio"] = volume_ratio
        total_word_count = int(settings.get("total_word_count") or 0)
        if total_word_count and "target_word_count" in project_columns:
            project_values["target_word_count"] = total_word_count
        if project_values:
            connection.execute(update(project).where(project.c.id == project_id).values(**project_values))
        # 旧库可能还没加 plan_brief 列：没有就跳过，不阻断大纲保存。
        volume_columns = {column["name"] for column in inspect(connection).get_columns(volume.name)}
        brief = settings.get("plan_brief")
        brief_columns = {}
        if brief is not None and "plan_brief" in volume_columns:
            # MySQL 的 JSON 列由 storage_values 统一编码；sqlite 需要先转字符串。
            brief_columns["plan_brief"] = (brief if connection.dialect.name == "mysql"
                                           else json.dumps(brief, ensure_ascii=False))
        outline_id = insert_row(connection, outline, project_id=project_id, version_no=version, status="draft",
                                **artifact.model_dump(exclude={"volumes"}))
        volume_ids = []
        beat_count = 0
        foreshadow_count = 0
        for number, planned in enumerate(artifact.volumes, 1):
            assigned_number = int(volume_number) + number - 1 if volume_number is not None else number
            budget = (settings.get("volume_budgets") or {}).get(assigned_number)
            target_word_min, target_word_max = budget if budget else (
                int(settings.get("target_word_min") or 0),
                int(settings.get("target_word_max") or 0))
            volume_id = insert_row(
                connection, volume, outline_id=outline_id, volume_number=assigned_number,
                **planned.model_dump(exclude={"beats", "foreshadows"}),
                min_foreshadows=int(settings.get("min_foreshadows") or 0),
                foreshadow_categories=settings.get("foreshadow_categories") or [],
                target_word_min=int(target_word_min),
                target_word_max=int(target_word_max),
                plot_progression=settings.get("plot_progression") or "",
                **brief_columns)
            volume_ids.append(volume_id)
            for order, item in enumerate(planned.beats, 1):
                insert_row(connection, beat, volume_id=volume_id, sort_order=order,
                           **item.model_dump(exclude={"stage_index"}))
                beat_count += 1
            for item in planned.foreshadows:
                details = item.details
                if item.scope:
                    details = f"{details}\n【承载范围】{item.scope}" if details else f"【承载范围】{item.scope}"
                if item.payoff:
                    details = f"{details}\n【回填计划】{item.payoff}" if details else f"【回填计划】{item.payoff}"
                insert_row(connection, foreshadow_table, project_id=project_id,
                           title=item.title.strip()[:200], category=normalize_category(item.category)[:32],
                           level=getattr(item, "level", "volume") or "volume",
                           target_volume_id=volume_id if getattr(item, "level", "volume") == "volume" else None,
                           status="planned", source="outline", summary=item.summary[:4000],
                           details=details[:20000], planted_outline_id=outline_id,
                           planted_volume_id=volume_id)
                foreshadow_count += 1
        return OutlineReceipt(project_id=project_id, outline_id=outline_id, version_no=version,
                              volume_ids=volume_ids, plot_beat_count=beat_count,
                              foreshadow_count=foreshadow_count)


def next_volume_number(engine, project_id: int) -> int:
    outline, volume = tables["novel_outline"], tables["novel_outline_volume"]
    with transaction(engine) as connection:
        current = connection.scalar(select(func.max(volume.c.volume_number)).join(
            outline, volume.c.outline_id == outline.c.id).where(outline.c.project_id == project_id))
    return int(current or 0) + 1


def outline_volume_number(engine, outline_id: int) -> int:
    volume = tables["novel_outline_volume"]
    with transaction(engine) as connection:
        current = connection.scalar(select(func.min(volume.c.volume_number)).where(
            volume.c.outline_id == outline_id))
    return int(current or 1)


def save_world_draft(engine, project_id: int, artifact: WorldDraft) -> dict:
    world = tables["novel_world"]
    with transaction(engine) as connection:
        get_row(connection, tables["novel_project"], project_id, lock=True)
        version = (connection.scalar(select(func.max(world.c.version_no)).where(
            world.c.project_id == project_id)) or 0) + 1
        connection.execute(update(world).where(world.c.project_id == project_id).values(is_current=False))
        template = artifact.template.model_dump(mode="json")
        world_id = insert_row(
            connection, world, project_id=project_id, version_no=version, is_current=True,
            title=artifact.title[:200], summary=artifact.summary, era=artifact.era,
            history=artifact.history, rules=artifact.rules, cultures=artifact.cultures,
            template=template)
    return {"world_id": world_id, "version_no": version, "title": artifact.title, "summary": artifact.summary}


def clean_chapter_summary(summary: str) -> str:
    """Keep foreshadow assignments in structured fields, not in the prose plan text."""
    lines = [line for line in (summary or "").splitlines()
             if not re.match(r"^\s*伏笔\s*[：:]", line)]
    return "\n".join(lines).strip()


def plot_budget_problem(connection, volume) -> str | None:
    """剧情节点总预算不得超过本卷目标的 110%。"""
    budget = int(volume.get("target_word_max") or volume.get("target_word_min") or 0)
    if not budget:
        return None
    rows = connection.execute(select(
        tables["novel_plot_beat"].c.title, tables["novel_plot_beat"].c.target_words).where(
        tables["novel_plot_beat"].c.volume_id == volume["id"])).mappings().all()
    total = sum(int(row["target_words"] or 0) for row in rows)
    if total and total > round(budget * 1.1):
        return f"剧情节点总预算 {total} 字超过本卷目标 {budget} 字的 110%（上限 {round(budget * 1.1)}）"
    return None


def plan_snapshot(connection, project_id: int, volume_id: int):
    """读取规划需要的分卷、角色与伏笔快照。"""
    volume = get_row(connection, tables["novel_outline_volume"], volume_id)
    valid_character_ids = {int(value) for value in connection.scalars(select(
        tables["novel_character"].c.id).where(
        tables["novel_character"].c.project_id == project_id))}
    foreshadows = {row["id"]: row for row in connection.execute(select(foreshadow_table).where(
        foreshadow_table.c.project_id == project_id,
        foreshadow_table.c.status.notin_(("abandoned",)))).mappings()}
    valid_beat_ids = {int(value) for value in connection.scalars(select(
        tables["novel_plot_beat"].c.id).where(
        tables["novel_plot_beat"].c.volume_id == volume_id))}
    return volume, valid_character_ids, foreshadows, valid_beat_ids


def validate_plan_item(item, foreshadows, valid_beat_ids=None) -> None:
    """单章规划的引用校验：伏笔必须真实存在，否则由调用方决定重试还是跳过。"""
    for foreshadow_id in [*item.foreshadow_ids, *item.consume_foreshadow_ids]:
        if int(foreshadow_id) not in foreshadows:
            raise HTTPException(502, f"章节规划引用了不存在的伏笔 {foreshadow_id}")
    beat_id = getattr(item, "plot_beat_id", None)
    if beat_id is not None and valid_beat_ids is not None and int(beat_id) not in valid_beat_ids:
        raise HTTPException(502, f"章节规划引用的剧情节点 {beat_id} 不属于当前卷")


def insert_plan_item(connection, project_id: int, volume_id: int, volume, number: int, item,
                     valid_character_ids, foreshadows, linked_ids) -> dict:
    """写入单章规划：章节行、出场角色、伏笔链路与新伏笔，返回回执条目。"""
    chapter = tables["novel_chapter"]
    theme = clean_chapter_summary(getattr(item, "theme", ""))
    chapter_summary = theme or clean_chapter_summary(item.summary)
    previous_row = connection.execute(select(chapter.c.id, chapter.c.plan, chapter.c.summary).where(
        chapter.c.project_id == project_id,
        chapter.c.chapter_number < number).order_by(chapter.c.chapter_number.desc()).limit(1)).mappings().first()
    next_row = connection.execute(select(chapter.c.plan, chapter.c.summary).where(
        chapter.c.project_id == project_id,
        chapter.c.chapter_number > number).order_by(chapter.c.chapter_number.asc()).limit(1)).mappings().first()

    def plan_theme(row):
        if not row:
            return ""
        raw = row.get("plan")
        if isinstance(raw, (str, bytes, bytearray)) and raw:
            try:
                raw = json.loads(raw)
            except (TypeError, ValueError):
                raw = {}
        return str((raw.get("theme") if isinstance(raw, dict) else "") or row.get("summary") or "").strip()

    plan_payload = {
        "version": 1,
        "theme": theme,
        "contract": planned_contract(theme, plan_theme(previous_row), plan_theme(next_row)),
        "cast": [entry.model_dump() for entry in getattr(item, "cast", [])],
        "scenes": [entry.model_dump() for entry in getattr(item, "scenes", [])],
        "parent_node_id": (getattr(item, "parent_node_id", "")
                           or (str(item.plot_beat_id) if getattr(item, "plot_beat_id", None) else "")),
        "arc_id": getattr(item, "arc_id", ""),
        "chapter_function": getattr(item, "chapter_function", ""),
        "thread_ids": list(getattr(item, "thread_ids", []) or []),
    }
    chapter_id = insert_row(
        connection, chapter, project_id=project_id, volume_id=volume_id,
        chapter_number=number, status="planned", content="", word_count=0,
        **{**item.model_dump(exclude={"foreshadow_ids", "consume_foreshadow_ids", "new_foreshadows",
                                      "character_ids", "theme", "cast", "scenes", "parent_node_id",
                                      "arc_id", "chapter_function", "thread_ids"}),
           "summary": chapter_summary, "plan": plan_payload})
    entry = {"chapter_id": chapter_id, "chapter_number": number, "title": item.title}
    cast_ids = [entry.character_id for entry in getattr(item, "cast", [])
                if getattr(entry, "presence", "present") == "present" and entry.character_id is not None]
    for character_id in dict.fromkeys([*item.character_ids, *cast_ids]):
        if int(character_id) in valid_character_ids:
            connection.execute(insert(chapter_character).values(
                chapter_id=chapter_id, character_id=int(character_id)))
    for order, foreshadow_id in enumerate(dict.fromkeys(item.foreshadow_ids), 1):
        fid = int(foreshadow_id)
        connection.execute(insert(foreshadow_chapter).values(
            foreshadow_id=fid, chapter_id=chapter_id, sort_order=order))
        if foreshadows.get(fid, {}).get("status") not in {"consumed", "abandoned"}:
            connection.execute(update(foreshadow_table).where(
                foreshadow_table.c.id == fid, foreshadow_table.c.project_id == project_id,
            ).values(planted_outline_id=volume.get("outline_id"), planted_volume_id=volume_id,
                     planted_chapter_id=chapter_id, status="planted", updated_at=utcnow()))
        linked_ids.add(fid)
    for order, foreshadow_id in enumerate(dict.fromkeys(item.consume_foreshadow_ids), 1):
        fid = int(foreshadow_id)
        connection.execute(insert(foreshadow_chapter).values(
            foreshadow_id=fid, chapter_id=chapter_id, sort_order=order))
        connection.execute(update(foreshadow_table).where(
            foreshadow_table.c.id == fid, foreshadow_table.c.project_id == project_id,
        ).values(consumed_outline_id=volume.get("outline_id"), consumed_volume_id=volume_id,
                 consumed_chapter_id=chapter_id, status="consumed", updated_at=utcnow()))
        linked_ids.add(fid)
    for new in item.new_foreshadows:
        if new.level == "book":
            project_row = tables["novel_project"]
            target_words = int(connection.scalar(select(project_row.c.target_word_count).where(
                project_row.c.id == project_id)) or 0)
            total_chapters = max(1, (target_words + 2999) // 3000) if target_words else max(
                1, int(connection.scalar(select(func.max(chapter.c.chapter_number)).where(
                    chapter.c.project_id == project_id)) or 1))
            if number > total_chapters * 0.7:
                raise HTTPException(409, "全书级伏笔只能在全书前 70% 预埋，当前章节已超出限制")
        details = new.details
        if new.scope:
            details = f"{details}\n【承载范围】{new.scope}" if details else f"【承载范围】{new.scope}"
        if new.payoff:
            details = f"{details}\n【回填计划】{new.payoff}" if details else f"【回填计划】{new.payoff}"
        fid = insert_row(
            connection, foreshadow_table, project_id=project_id, title=new.title.strip()[:200],
            category=normalize_category(new.category)[:32], status="planted", source="chapter",
            level=getattr(new, "level", "volume") or "volume",
            target_volume_id=volume_id if getattr(new, "level", "volume") == "volume" else None,
            summary=new.summary[:4000], details=details[:20000],
            planted_outline_id=volume.get("outline_id"), planted_volume_id=volume_id,
            planted_chapter_id=chapter_id)
        connection.execute(insert(foreshadow_chapter).values(
            foreshadow_id=fid, chapter_id=chapter_id, sort_order=1))
        linked_ids.add(fid)
    if previous_row:
        previous_plan = previous_row.get("plan")
        if isinstance(previous_plan, (str, bytes, bytearray)) and previous_plan:
            try:
                previous_plan = json.loads(previous_plan)
            except (TypeError, ValueError):
                previous_plan = {}
        if isinstance(previous_plan, dict) and isinstance(previous_plan.get("contract"), dict):
            previous_contract = previous_plan["contract"]
            if not previous_contract.get("next") and theme:
                previous_contract["next"] = theme
                json_columns = legacy_json_columns(connection, chapter.name)
                connection.execute(update(chapter).where(chapter.c.id == previous_row["id"]).values(
                    **storage_values({"plan": previous_plan}, json_columns)))
    return entry


def set_planned_range(engine, volume_id: int, start: int, end: int) -> None:
    """把本卷规划覆盖的章号区间合并进分卷（只扩不缩，便于之后补齐缺号）。"""
    volume = tables["novel_outline_volume"]
    with transaction(engine) as connection:
        row = get_row(connection, volume, volume_id)
        low = min(int(row.get("planned_chapter_start") or start), int(start))
        high = max(int(row.get("planned_chapter_end") or end), int(end))
        connection.execute(update(volume).where(volume.c.id == volume_id).values(
            planned_chapter_start=low, planned_chapter_end=high))


def save_chapter_plan(engine, project_id: int, volume_id: int, start: int,
                      artifact: ChapterPlanDraft) -> ChapterPlanReceipt:
    """整卷一次写入（保留给没有字数预算的分卷与旧客户端）。"""
    project = tables["novel_project"]
    with transaction(engine) as connection:
        get_row(connection, project, project_id, lock=True)
        volume, valid_character_ids, foreshadows, valid_beat_ids = plan_snapshot(connection, project_id, volume_id)
        problem = plot_budget_problem(connection, volume)
        if problem:
            raise HTTPException(409, problem)
        for item in artifact.chapters:
            validate_plan_item(item, foreshadows, valid_beat_ids)
        validate_chapter_plan_uniqueness(connection, project_id, artifact.chapters)
        taken = connection.scalar(select(tables["novel_chapter"].c.id).where(
            tables["novel_chapter"].c.project_id == project_id,
            tables["novel_chapter"].c.chapter_number.between(start, start + len(artifact.chapters) - 1),
        ).limit(1))
        if taken is not None:
            highest = connection.scalar(select(func.max(tables["novel_chapter"].c.chapter_number)).where(
                tables["novel_chapter"].c.project_id == project_id))
            raise HTTPException(409, f"规划范围内已有章节，请选择未使用的章号；本项目下一个可用章号是 {int(highest or 0) + 1}")
        linked_ids, entries = set(), []
        for number, item in enumerate(artifact.chapters, start):
            entries.append(insert_plan_item(connection, project_id, volume_id, volume, number, item,
                                            valid_character_ids, foreshadows, linked_ids))
        return ChapterPlanReceipt(project_id=project_id, volume_id=volume_id, chapters=entries,
                                  foreshadow_count=len(linked_ids))


def save_planned_chapter(engine, project_id: int, volume_id: int, number: int, item):
    """逐章规划：只写入一章，独立事务，失败不影响已保存的前几章。"""
    project = tables["novel_project"]
    with transaction(engine) as connection:
        get_row(connection, project, project_id, lock=True)
        volume, valid_character_ids, foreshadows, valid_beat_ids = plan_snapshot(connection, project_id, volume_id)
        problem = plot_budget_problem(connection, volume)
        if problem:
            raise HTTPException(409, problem)
        validate_plan_item(item, foreshadows, valid_beat_ids)
        validate_chapter_plan_uniqueness(connection, project_id, [item], exclude_number=number)
        linked_ids = set()
        entry = insert_plan_item(connection, project_id, volume_id, volume, number, item,
                                 valid_character_ids, foreshadows, linked_ids)
        return entry, len(linked_ids)


def validate_chapter_plan_uniqueness(connection, project_id: int, items, exclude_number=None) -> None:
    """保存前防重：标题/主题不得与已有或同批次其他章节重复或高度相似。"""
    usage = chapter_plan_usage(connection, project_id, exclude_number)
    for item in items:
        title = str(getattr(item, "title", "") or "").strip()
        theme = clean_chapter_summary(getattr(item, "theme", "") or "")
        problem = chapter_plan_uniqueness_problem(title, theme, usage)
        if problem:
            raise HTTPException(409, f"章节命名冲突：{problem}")
        usage["titles"].append(title)
        usage["themes"].append(theme)


def require_empty_plan(chapter):
    if chapter["status"] != "planned" or chapter["content"].strip():
        raise HTTPException(409, "只能给尚无正文的计划章节生成初稿")


def save_draft(engine, chapter_id: int, content: str, original: dict, character_updates=(),
               word_range: dict | None = None) -> DraftReceipt:
    """Save正文; ``character_updates`` is accepted only for legacy callers."""
    chapter = tables["novel_chapter"]
    count = visible_length(content)
    with transaction(engine) as connection:
        json_columns = legacy_json_columns(connection, chapter.name)
        current = response_row(get_row(connection, chapter, chapter_id, lock=True), json_columns)
        import_guard.ensure_writable(engine, current["project_id"], "改写正文", connection=connection)
        require_empty_plan(current)
        if any(current[key] != original[key] for key in ("project_id", "volume_id", "chapter_number", "title", "summary")):
            raise HTTPException(409, "生成期间章节计划发生变化，请重新生成")
        # 正文落库与人物档案解耦；人物档案由后续分析/一致性核对处理。
        values = {"content": content, "word_count": count, "status": "draft"}
        if "check_state" in chapter.c:
            values["check_state"] = ({"word_range": {"min": int(word_range["min"]), "max": int(word_range["max"])}}
                                     if word_range else None)
        connection.execute(update(chapter).where(chapter.c.id == chapter_id).values(
            **storage_values(values, json_columns)))
        return DraftReceipt(chapter_id=chapter_id, word_count=count)


def save_chapter_conflicts(engine, chapter_id: int, conflicts) -> None:
    """保存本章与事实词典的矛盾；空列表写 NULL，表示没有发现矛盾。"""
    chapter = tables["novel_chapter"]
    items = [{"name": str(item.get("name") or "")[:200],
              "fact_value": str(item.get("fact_value") or "")[:500],
              "conflict": str(item.get("conflict") or "")[:600]}
             for item in (conflicts or [])][:5]
    with transaction(engine) as connection:
        get_row(connection, chapter, chapter_id, lock=True)
        connection.execute(update(chapter).where(chapter.c.id == chapter_id).values(
            fact_conflicts=items or None))

def save_style_baseline(engine, project_id: int, baseline: dict) -> None:
    """保存全书文风基准（整份覆盖）。"""
    project = tables["novel_project"]
    with transaction(engine) as connection:
        get_row(connection, project, project_id, lock=True)
        connection.execute(update(project).where(project.c.id == project_id).values(style_baseline=baseline))


def save_chapter_summary(engine, chapter_id: int, summary: str) -> None:
    """保存事后摘要；只写"实际发生了什么"，不动章节计划摘要。"""
    chapter = tables["novel_chapter"]
    text = (summary or "").strip()[:2000]
    with transaction(engine) as connection:
        get_row(connection, chapter, chapter_id, lock=True)
        connection.execute(update(chapter).where(chapter.c.id == chapter_id).values(
            actual_summary=text or None))


def save_rewritten_draft(engine, chapter_id: int, content: str, original: dict, character_updates=()) -> DraftReceipt:
    """Replace正文; progress is normally populated by save_character_progress."""
    chapter = tables["novel_chapter"]
    count = visible_length(content)
    with transaction(engine) as connection:
        json_columns = legacy_json_columns(connection, chapter.name)
        current = response_row(get_row(connection, chapter, chapter_id, lock=True), json_columns)
        import_guard.ensure_writable(engine, current["project_id"], "改写正文", connection=connection)
        if any(current[key] != original[key] for key in (
                "project_id", "volume_id", "chapter_number", "title", "summary", "content", "status")):
            raise HTTPException(409, "重写期间章节发生变化，未覆盖原文，请刷新后重新重写")
        old_state = current.get("check_state") if isinstance(current.get("check_state"), dict) else {}
        kept = {"word_range": old_state.get("word_range")} if old_state.get("word_range") else None
        values = storage_values({"content": content, "word_count": count, "status": "draft",
                                 "check_state": kept}, json_columns)
        # Rewritten text may invalidate old progress evidence; the body hash
        # makes stale facts unreadable until the next analysis refreshes them.
        connection.execute(update(chapter).where(chapter.c.id == chapter_id).values(**values))
        return DraftReceipt(chapter_id=chapter_id, word_count=count)


def save_continued_draft(engine, chapter_id: int, continuation: str, original: dict) -> DraftReceipt:
    """Append generated prose only when its source chapter is still unchanged."""
    chapter = tables["novel_chapter"]
    addition = continuation.strip()
    if not addition:
        raise HTTPException(502, "续写结果为空，原文未修改")
    separator = "" if original["content"].endswith(("\n", "\r", " ", "\t")) else "\n\n"
    content = original["content"] + separator + addition
    if len(content) > 30000:
        raise HTTPException(502, "续写后正文超过 30000 字符上限，原文未修改")
    count = visible_length(content)
    with transaction(engine) as connection:
        json_columns = legacy_json_columns(connection, chapter.name)
        current = response_row(get_row(connection, chapter, chapter_id, lock=True), json_columns)
        import_guard.ensure_writable(engine, current["project_id"], "改写正文", connection=connection)
        if any(current[key] != original[key] for key in (
                "project_id", "volume_id", "chapter_number", "title", "summary", "content", "status")):
            raise HTTPException(409, "续写期间章节发生变化，未追加正文，请刷新后重新续写")
        old_state = current.get("check_state") if isinstance(current.get("check_state"), dict) else {}
        kept = {"word_range": old_state.get("word_range")} if old_state.get("word_range") else None
        values = storage_values({"content": content, "word_count": count, "status": "draft",
                                 "check_state": kept}, json_columns)
        connection.execute(update(chapter).where(chapter.c.id == chapter_id).values(**values))
        return DraftReceipt(chapter_id=chapter_id, word_count=count)


def load_chapter_check_state(engine, chapter_id: int) -> dict:
    """读取章节的正文检查状态（word_range / self_check / review / conformance）。"""
    chapter = tables["novel_chapter"]
    with engine.connect() as connection:
        raw = connection.execute(select(chapter.c.check_state).where(
            chapter.c.id == chapter_id)).scalar()
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, (str, bytes, bytearray)) and raw:
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def merge_chapter_check_state(engine, chapter_id: int, **parts) -> dict:
    """合并章节检查状态；正文变化时调用方负责先清空旧状态。"""
    chapter = tables["novel_chapter"]
    with transaction(engine) as connection:
        row = connection.execute(select(chapter.c.check_state).where(
            chapter.c.id == chapter_id).with_for_update()).scalar()
        if isinstance(row, dict):
            state = dict(row)
        elif isinstance(row, (str, bytes, bytearray)) and row:
            try:
                parsed = json.loads(row)
            except (TypeError, ValueError):
                parsed = {}
            state = parsed if isinstance(parsed, dict) else {}
        else:
            state = {}
        state.update(parts)
        json_columns = legacy_json_columns(connection, chapter.name)
        connection.execute(update(chapter).where(chapter.c.id == chapter_id).values(
            **storage_values({"check_state": state}, json_columns)))
    return state


def load_chapter_plan(engine, chapter_id: int) -> dict:
    chapter = tables["novel_chapter"]
    with engine.connect() as connection:
        raw = connection.execute(select(chapter.c.plan).where(
            chapter.c.id == chapter_id)).scalar()
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, (str, bytes, bytearray)) and raw:
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def merge_chapter_plan(engine, chapter_id: int, **parts) -> dict:
    chapter = tables["novel_chapter"]
    with transaction(engine) as connection:
        row = connection.execute(select(chapter.c.plan).where(
            chapter.c.id == chapter_id).with_for_update()).scalar()
        if isinstance(row, dict):
            plan = dict(row)
        elif isinstance(row, (str, bytes, bytearray)) and row:
            try:
                parsed = json.loads(row)
            except (TypeError, ValueError):
                parsed = {}
            plan = parsed if isinstance(parsed, dict) else {}
        else:
            plan = {}
        plan.update(parts)
        json_columns = legacy_json_columns(connection, chapter.name)
        connection.execute(update(chapter).where(chapter.c.id == chapter_id).values(
            **storage_values({"plan": plan}, json_columns)))
    return plan


PLAN_CAST_ROLE_LABELS = {
    "protagonist": "主角", "important": "重要配角", "supporting": "配角", "passerby": "路人",
}


def supplement_plan_cast_characters(engine, project_id: int, chapter_id: int,
                                    chapter_number: int) -> dict:
    """章节正文完成后，把章节规划里未建档的角色补成正式角色，并回填规划 character_id。"""
    chapter, character = tables["novel_chapter"], tables["novel_character"]
    cast_table = chapter_character
    changed = []
    with transaction(engine) as connection:
        json_columns = legacy_json_columns(connection, chapter.name)
        current = response_row(get_row(connection, chapter, chapter_id, lock=True), json_columns)
        plan = current.get("plan") if isinstance(current.get("plan"), dict) else {}
        cast = plan.get("cast") if isinstance(plan.get("cast"), list) else []
        if not cast:
            return {"resolved": 0, "created": 0}
        existing = {
            character_name_key(row["name"]): row["id"]
            for row in connection.execute(select(character.c.id, character.c.name).where(
                character.c.project_id == project_id)).mappings()
        }
        created = 0
        for entry in cast:
            if not isinstance(entry, dict):
                continue
            if entry.get("character_id"):
                continue
            name = str(entry.get("name") or "").strip()[:160]
            if not name:
                continue
            key = character_name_key(name)
            entity_id = existing.get(key)
            if entity_id is None:
                importance = entry.get("importance") or "supporting"
                presence = entry.get("presence") or "present"
                label = PLAN_CAST_ROLE_LABELS.get(importance, "配角")
                if presence == "mentioned":
                    label = f"{label} · 仅提及"
                summary = str(entry.get("action") or "章节规划中出现的新角色").strip()[:4000]
                entity_id = insert_row(
                    connection, character, project_id=project_id, faction_id=None,
                    name=name, role=f"{label} · 待完善"[:160],
                    summary=summary,
                    personality="", background="", goal="", motivation="", weakness="",
                    character_arc="", abilities="", gender="", age="", appearance="",
                    speech_style="", arc_stage="", profile_stale=True,
                    first_appearance_chapter=chapter_number if presence == "present" else None,
                    status="active")
                existing[key] = entity_id
                created += 1
            entry["character_id"] = int(entity_id)
            changed.append(name)
            if (entry.get("presence") or "present") == "present":
                exists = connection.scalar(select(cast_table.c.id).where(
                    cast_table.c.chapter_id == chapter_id,
                    cast_table.c.character_id == int(entity_id)).limit(1))
                if exists is None:
                    connection.execute(insert(cast_table).values(
                        chapter_id=chapter_id, character_id=int(entity_id)))
        if changed:
            plan["cast"] = cast
            connection.execute(update(chapter).where(chapter.c.id == chapter_id).values(
                **storage_values({"plan": plan}, json_columns)))
    return {"resolved": len(changed), "created": created}


def save_character_progress(engine, chapter_id: int, original: dict, updates=()) -> CharacterProgressReceipt:
    """Save analysis for an unchanged chapter without touching its正文."""
    chapter = tables["novel_chapter"]
    with transaction(engine) as connection:
        json_columns = legacy_json_columns(connection, chapter.name)
        current = response_row(get_row(connection, chapter, chapter_id, lock=True), json_columns)
        if any(current[key] != original[key] for key in (
                "project_id", "volume_id", "chapter_number", "title", "summary", "content", "status")):
            raise HTTPException(409, "分析期间章节发生变化，请刷新后重新分析")
        problems = replace_progress(connection, current, current["content"], updates, strict=False)
        return CharacterProgressReceipt(chapter_id=chapter_id, updated_count=len(updates) - len(problems),
                                        skipped_count=len(problems), warning="；".join(problems))
