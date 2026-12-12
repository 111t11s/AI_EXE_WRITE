"""把 P5 剧情分配转换成现有大纲简报（plan_brief）。"""

from __future__ import annotations

import re


def _stage_index(value: str, fallback: int) -> int:
    match = re.search(r"\d+", str(value or ""))
    return int(match.group()) if match else fallback


def _stages(volume: dict) -> list[dict]:
    raw = [item for item in (volume.get("stages") or []) if isinstance(item, dict)]
    if not raw:
        raw = [
            {"goal": volume.get("goal") or "进入本卷主线",
             "obstacle": "本卷的第一个阻碍", "result": "主角被卷入本卷冲突",
             "hook": "一个更大的问题出现"},
            {"goal": "推进本卷目标", "obstacle": volume.get("main_conflict") or "对手阻挠",
             "result": "拿到阶段成果并付出代价", "hook": "中点反转"},
            {"goal": "收束本卷", "obstacle": "最终阻碍",
             "result": volume.get("climax") or "完成本卷高潮",
             "hook": volume.get("ending_hook") or "下一卷的威胁"},
        ]
    stages = []
    for index, item in enumerate(raw, 1):
        stages.append({
            "index": index,
            "goal": str(item.get("goal") or "")[:1000],
            "obstacle": str(item.get("obstacle") or "")[:1000],
            "result": str(item.get("result") or "")[:1000],
            "payoff": [],
            "hook": str(item.get("hook") or "")[:1000],
        })
    return stages


def allocation_brief(volume: dict, characters: list[dict] | None = None) -> dict:
    """生成 write_outline 可直接消费的 plan_brief。

    - 阶段来自 allocation.stages；旧分配没有阶段时按目标/冲突/高潮补三段。
    - must_cast 只带姓名和阶段（创作实体尚未写入正式角色表，不伪造 character_id）。
    """
    characters = characters or []
    stages = _stages(volume)
    stage_count = len(stages)
    cast = []
    for arc in volume.get("character_arcs") or []:
        if not isinstance(arc, dict):
            continue
        name = str(arc.get("character") or "").strip()
        if not name:
            continue
        index = max(1, min(stage_count, _stage_index(str(arc.get("stage") or ""), 1)))
        cast.append({"name": name, "role": str(arc.get("stage") or "本卷角色")[:60],
                     "stages": [index], "scenes": str(arc.get("change") or "")[:4000]})
    factions = []
    for goal in volume.get("faction_goals") or []:
        if not isinstance(goal, dict):
            continue
        name = str(goal.get("faction") or "").strip()
        if not name:
            continue
        factions.append({"mode": "reuse", "name": name, "goal": str(goal.get("goal") or "")[:500],
                         "relation": str(goal.get("obstruction") or "")[:500]})
    word_min = int(volume.get("target_word_min") or 0)
    word_max = int(volume.get("target_word_max") or 0)
    return {
        "volume_number": int(volume.get("volume_number") or 1),
        "function": "本卷推进",
        "theme": (str(volume.get("title") or "") + "：" + str(volume.get("goal") or ""))[:500],
        "main_conflict": str(volume.get("main_conflict") or "")[:1000],
        "opening_strategy": str(volume.get("pacing") or "")[:300],
        "stages": stages,
        "must_events": [str(item)[:300] for item in (volume.get("must_events") or []) if str(item).strip()][:8],
        "must_not": [],
        "must_cast": cast,
        "cast_requirements": [],
        "faction_requirements": factions,
        "foreshadow_intent": {"consume": [], "plant": []},
        "ending_hook": str(volume.get("ending_hook") or "")[:1000],
        "word_range": [word_min, word_max],
        "strict": True,
    }


def allocation_coverage_errors(allocation, faction_names: list[str],
                               character_names: list[str]) -> list[str]:
    """校验分配是否覆盖全部定稿实体，且没有编造未定稿的势力/角色。"""
    expected_factions = {str(name).strip() for name in faction_names if str(name).strip()}
    expected_characters = {str(name).strip() for name in character_names if str(name).strip()}
    seen_factions, seen_characters = set(), set()
    unknown = set()
    for volume in (allocation.get("volumes") or []):
        for goal in (volume.get("faction_goals") or []):
            name = str((goal or {}).get("faction") or "").strip()
            if name:
                seen_factions.add(name)
                if name not in expected_factions:
                    unknown.add(f"势力「{name}」")
        for arc in (volume.get("character_arcs") or []):
            name = str((arc or {}).get("character") or "").strip()
            if name:
                seen_characters.add(name)
                if name not in expected_characters:
                    unknown.add(f"角色「{name}」")
    errors = []
    missing_factions = sorted(expected_factions - seen_factions)
    missing_characters = sorted(expected_characters - seen_characters)
    if missing_factions:
        errors.append("未覆盖定稿势力：" + "、".join(missing_factions))
    if missing_characters:
        errors.append("未覆盖定稿角色：" + "、".join(missing_characters))
    if unknown:
        errors.append("出现未定稿实体：" + "、".join(sorted(unknown)))
    return errors


def character_appearance_errors(characters: list[dict], volume_count: int) -> list[str]:
    """校验锁定角色的出场/铺垫卷是否落在本次分配的真实卷范围内。"""
    errors = []
    count = max(1, int(volume_count or 1))
    for item in characters:
        if not item.get("locked"):
            continue
        draft = item.get("draft") or {}
        name = str(item.get("name") or "角色").strip()
        debut = int(draft.get("debut_volume") or 1)
        setup = int(draft.get("setup_volume") or 0)
        if debut < 1 or debut > count:
            errors.append(f"{name} 出场卷第 {debut} 超出本次 {count} 卷")
        if setup and setup >= debut:
            errors.append(f"{name} 铺垫卷第 {setup} 不早于出场卷第 {debut}")
    return errors
