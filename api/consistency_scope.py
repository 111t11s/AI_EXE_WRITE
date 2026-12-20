"""一致性核对的项目事实索引与阶段上下文裁剪。"""

from __future__ import annotations

import json
import re
from collections import Counter


MAX_STAGE_CONTEXT = 60_000
MAX_SCOPE_CHARACTERS = 18


class ConsistencyContextError(RuntimeError):
    pass


def _text(value, limit: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, default=str)
    value = re.sub(r"\s+", " ", value).strip()
    return value if len(value) <= limit else value[:limit].rstrip() + "…"


def _pick(row: dict, fields, limits) -> dict:
    result = {}
    for key in fields:
        if key not in row:
            continue
        value = row.get(key)
        if value is None or isinstance(value, (int, float, bool)):
            result[key] = value
        else:
            result[key] = _text(value, limits.get(key, 500))
    return result


def _compact_project(context):
    return _pick(context.get("project") or {}, ("id", "title", "genre", "setting", "tone", "premise",
                                               "protagonist_goal", "target_length"),
                 {"setting": 700, "premise": 800, "protagonist_goal": 700})


def _compact_world(context):
    return _pick(context.get("world") or {}, ("id", "title", "era", "summary", "history", "rules", "cultures"),
                 {"era": 300, "summary": 1200, "history": 700, "rules": 2600, "cultures": 900})


def _compact_outline(context):
    return _pick(context.get("outline") or {}, ("id", "version_no", "summary", "central_conflict", "themes"),
                 {"summary": 1200, "central_conflict": 600, "themes": 500})


def _compact_character(row: dict) -> dict:
    return _pick(row, ("id", "name", "role", "summary", "goal", "motivation", "abilities",
                       "weakness", "character_arc", "status", "first_appearance_chapter", "faction_id"),
                 {"summary": 350, "goal": 350, "motivation": 350, "abilities": 600,
                  "weakness": 300, "character_arc": 350})


def _compact_volume(volume: dict) -> dict:
    row = _pick(volume, ("id", "volume_number", "title", "summary", "protagonist_goal",
                         "main_conflict", "climax", "ending_hook", "plot_progression",
                         "target_word_min", "target_word_max"),
                {"summary": 650, "protagonist_goal": 450, "main_conflict": 400,
                 "climax": 350, "ending_hook": 300, "plot_progression": 450})
    row["beats"] = [_pick(beat, ("id", "node_number", "title", "summary"), {"summary": 350})
                    for beat in (volume.get("beats") or [])[:20]]
    row["cast"] = [_pick(cast, ("id", "character_id", "scenes"), {"scenes": 350})
                   for cast in (volume.get("cast") or [])[:20]]
    return row


def _compact_foreshadow(row: dict) -> dict:
    return _pick(row, ("id", "title", "category", "status", "source", "summary",
                       "planted_chapter_id", "consumed_chapter_id",
                       "planted_volume_id", "consumed_volume_id"),
                 {"title": 200, "summary": 600})


def _basis_values(issues) -> tuple[set, set, set, dict, str]:
    character_ids, volume_ids, foreshadow_ids = set(), set(), set()
    other_ids = {}
    text = []
    for issue in issues or []:
        row = issue if isinstance(issue, dict) else issue.model_dump(mode="json")
        text.append(json.dumps(row, ensure_ascii=False, default=str))
        basis = row.get("basis") or {}
        record_id = basis.get("record_id")
        kind = basis.get("kind")
        if not isinstance(record_id, int):
            continue
        if kind == "character":
            character_ids.add(record_id)
        elif kind == "volume":
            volume_ids.add(record_id)
        elif kind == "foreshadow":
            foreshadow_ids.add(record_id)
        else:
            other_ids.setdefault(kind, set()).add(record_id)
    return character_ids, volume_ids, foreshadow_ids, other_ids, "\n".join(text)


def build_consistency_scope(context: dict, chapters=None, *, include_content=True,
                             text="", basis_issues=None, max_chars=MAX_STAGE_CONTEXT) -> dict:
    """只保留当前阶段需要的项目事实，避免把全部档案复制进每次模型调用。"""
    chapters = chapters or []
    chapter_ids = {row.get("id") for row in chapters if row.get("id") is not None}
    chapter_numbers = {row.get("id"): row.get("chapter_number") for row in chapters}
    # 伏笔回收的辅助章节：不在本次核对范围，只用于比对伏笔前后。
    payoff_rows = [row for row in context.get("payoff_chapters") or []
                   if row.get("id") not in chapter_ids]
    chapter_numbers.update({row.get("id"): row.get("chapter_number") for row in payoff_rows})
    volume_ids = {row.get("volume_id") for row in chapters if row.get("volume_id") is not None}
    if include_content:
        text = "\n".join([text, *(row.get("content") or "" for row in chapters)])
    text = text or ""
    basis_characters, basis_volumes, basis_foreshadows, other_basis, basis_text = _basis_values(basis_issues)
    text = f"{text}\n{basis_text}"
    volume_ids |= basis_volumes

    characters = context.get("characters") or []
    all_names = {row["id"]: row.get("name") or "" for row in characters}
    scores = Counter()
    for row in characters:
        name = row.get("name") or ""
        if name:
            scores[row["id"]] = text.count(name)
    cast_ids = {cast.get("character_id") for volume in context.get("volumes") or []
                if volume.get("id") in volume_ids for cast in volume.get("cast") or []}
    chosen = [row for row in characters
              if scores[row["id"]] > 0 or row["id"] in basis_characters or row["id"] in cast_ids]
    if not chosen:
        chosen = characters[:4]
    chosen = sorted(chosen, key=lambda row: (-scores[row["id"]], row["id"]))[:MAX_SCOPE_CHARACTERS]
    chosen_ids = {row["id"] for row in chosen}

    relationships = []
    for row in context.get("character_relationships") or []:
        if row.get("source_character_id") in chosen_ids and row.get("target_character_id") in chosen_ids:
            relationships.append(_pick(row, ("id", "source_character_id", "target_character_id",
                                             "relationship_type", "description", "changed_at_chapter"),
                                       {"relationship_type": 160, "description": 350}))

    volumes = [_compact_volume(row) for row in context.get("volumes") or []
               if row.get("id") in volume_ids]
    if not volumes and not chapters:
        volumes = [_compact_volume(row) for row in (context.get("volumes") or [])[:2]]

    foreshadows = []
    for row in context.get("foreshadows") or []:
        relevant = (
            row.get("planted_chapter_id") in chapter_ids
            or row.get("consumed_chapter_id") in chapter_ids
            or row.get("id") in basis_foreshadows
            or (row.get("title") and row["title"] in text)
        )
        if relevant:
            item = _compact_foreshadow(row)
            item["planted_chapter_number"] = chapter_numbers.get(row.get("planted_chapter_id"))
            item["consumed_chapter_number"] = chapter_numbers.get(row.get("consumed_chapter_id"))
            foreshadows.append(item)
    foreshadows = foreshadows[:20]

    faction_ids = {row.get("faction_id") for row in chosen if row.get("faction_id")}
    faction_rows = sorted(context.get("faction") or [],
                          key=lambda row: row.get("id") in other_basis.get("faction", set()), reverse=True)
    factions = [_pick(row, ("id", "name", "faction_type", "alignment", "behavior", "summary", "goal", "leader", "territory",
                            "advantages", "weaknesses", "relations"),
                      {"summary": 350, "goal": 450, "leader": 200, "territory": 250,
                       "advantages": 350, "weaknesses": 350, "relations": 350})
                for row in faction_rows][:10]
    region_rows = sorted(context.get("region") or [],
                         key=lambda row: row.get("id") in other_basis.get("region", set()), reverse=True)
    regions = [_pick(row, ("id", "name", "summary", "description", "features"),
                     {"summary": 300, "description": 350, "features": 300})
               for row in region_rows][:10]
    power_rows = sorted(context.get("power_system") or [],
                        key=lambda row: row.get("id") in other_basis.get("power_system", set()), reverse=True)
    power_systems = [_pick(row, ("id", "name", "summary", "rules", "levels", "limitations"),
                           {"summary": 350, "rules": 700, "levels": 500, "limitations": 400})
                     for row in power_rows][:8]
    power_ranks = [_pick(row, ("id", "power_system_id", "rank_order", "name", "capabilities",
                               "description", "requirements"),
                         {"capabilities": 450, "description": 350, "requirements": 300})
                   for row in context.get("power_ranks") or []][:20]
    cheat_rows = sorted(context.get("cheat_system") or [],
                        key=lambda row: row.get("id") in other_basis.get("cheat_system", set()), reverse=True)
    cheat_systems = [_pick(row, ("id", "name", "summary", "rules", "cost", "costs"),
                           {"summary": 350, "rules": 700, "cost": 400, "costs": 400})
                     for row in cheat_rows][:6]

    scope = {
        "project": _compact_project(context),
        "world": _compact_world(context),
        "outline": _compact_outline(context),
        "characters": [_compact_character(row) for row in chosen],
        "character_relationships": relationships[:30],
        "volumes": volumes,
        "foreshadows": foreshadows,
        "faction": factions,
        "region": regions,
        "power_system": power_systems,
        "power_ranks": power_ranks,
        "cheat_system": cheat_systems,
        "selected_chapters": [
            {**{key: row.get(key) for key in ("id", "project_id", "volume_id", "chapter_number",
                                              "title", "summary", "status")},
             **({"content": row.get("content") or ""} if include_content else {})}
            for row in chapters
        ],
        "selected_chapter_count": len(chapters),
        "selected_chapter_numbers": [row.get("chapter_number") for row in chapters],
        "foreshadow_payoffs": [
            {**{key: pair.get(key) for key in ("foreshadow_id", "title", "category", "summary", "status")},
             "planted_chapter_number": chapter_numbers.get(pair.get("planted_chapter_id")),
             "consumed_chapter_number": chapter_numbers.get(pair.get("consumed_chapter_id"))}
            for pair in context.get("payoff_pairs") or []
        ],
        "auxiliary_chapters": [
            {**{key: row.get(key) for key in ("id", "chapter_number", "title")},
             "foreshadow_titles": row.get("foreshadow_titles") or [],
             **({"content": row.get("content") or ""} if include_content else {})}
            for row in payoff_rows
        ],
        "id_note": "id 是数据库内部主键，不是章节号或卷号；章节顺序只看 selected_chapters 的 chapter_number，卷顺序只看 volumes 的 volume_number。未出现在 selected_chapters 的 chapter_id 不属于本次核对范围；auxiliary_chapters 是为核对伏笔回收而额外读取的预埋章节，不算核对范围。",
        "known_health_issues": [dict(row) for row in (context.get("known_health_issues") or [])][:8],
        "scope_notes": list(context.get("scope_notes") or []) + [
            "本阶段只加载当前分片相关的人物、分卷、剧情节点、伏笔和世界规则，未加载无关档案。",
            *(["known_health_issues 是全书体检已经发现的形式问题（章号/引号/字数/摘要/形态/自报数字等），"
               "不要重复上报；只有它们直接导致语义偏移时才在 explanation 里引用。"]
              if context.get("known_health_issues") else []),
            *(["伏笔回收的双重核对：auxiliary_chapters 只用于比对伏笔前后是否一致，不能据此判定其他偏移。"]
              if payoff_rows else [])],
    }
    scope = fit_scope_budget(scope, max_chars=max_chars)
    return scope


def fit_scope_budget(scope: dict, *, max_chars=MAX_STAGE_CONTEXT) -> dict:
    def size(value):
        return len(json.dumps(value, ensure_ascii=False, default=str))

    if size(scope) <= max_chars:
        return scope
    # 体检已知项只是提示，不够预算时先砍它，别因为提示挤掉正文证据。
    if scope.get("known_health_issues"):
        scope["known_health_issues"] = [dict(row, detail=_text(row.get("detail"), 120))
                                        for row in scope["known_health_issues"][:4]]
        if size(scope) > max_chars:
            scope["known_health_issues"] = []
            scope["scope_notes"] = [*(scope.get("scope_notes") or []),
                                    "体检已知项因上下文预算被省略。"]
        if size(scope) <= max_chars:
            return scope
    # 先删可选资料，再压缩长字段；章节正文保持完整，避免破坏原文证据。
    for key in ("power_system", "power_ranks", "cheat_system", "region", "faction"):
        scope[key] = []
        if size(scope) <= max_chars:
            return scope
    for character in scope.get("characters") or []:
        for key in ("summary", "goal", "motivation", "abilities", "weakness", "character_arc"):
            character[key] = _text(character.get(key), 180)
        if size(scope) <= max_chars:
            return scope
    for volume in scope.get("volumes") or []:
        for key in ("summary", "protagonist_goal", "main_conflict", "climax", "ending_hook", "plot_progression"):
            volume[key] = _text(volume.get(key), 180)
        for beat in volume.get("beats") or []:
            beat["summary"] = _text(beat.get("summary"), 160)
        if size(scope) <= max_chars:
            return scope
    scope["world"] = _pick(scope.get("world") or {}, ("id", "title", "era", "summary", "rules"),
                           {"summary": 500, "rules": 900, "era": 160})
    scope["outline"] = _pick(scope.get("outline") or {}, ("id", "version_no", "summary", "central_conflict"),
                             {"summary": 400, "central_conflict": 250})
    scope["character_relationships"] = (scope.get("character_relationships") or [])[:10]
    if size(scope) <= max_chars:
        return scope
    # 最后才压缩伏笔回收的辅助章节正文：它只用于前后比对，正文可以逐级变短。
    for limit in (3000, 1500, 600):
        for row in scope.get("auxiliary_chapters") or []:
            row["content"] = _text(row.get("content"), limit)
        if size(scope) <= max_chars:
            return scope
    for row in scope.get("auxiliary_chapters") or []:
        row.pop("content", None)
    scope["scope_notes"] = [*(scope.get("scope_notes") or []),
                            "辅助章节正文因上下文预算被省略，仅保留章节号与伏笔标题。"]
    if size(scope) <= max_chars:
        return scope
    raise ConsistencyContextError(
        f"当前阶段资料仍有 {size(scope)} 字符，超过安全预算 {max_chars}；请缩小分片章节范围后重试")
