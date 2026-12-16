"""角色模板与势力模板的关联同步，以及缺失势力模板的自动创建任务。"""

import hashlib
import re
import threading

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from agents import writing_agents as agents
from agents.llm_streaming import emit_generation_event
from api import generation_jobs
from api.batch_jobs import retry_operation
from api.novel_writing_api import generate
from api.writing_schemas import WritingInput
from db import character_templates as character_db
from db import faction_templates as faction_db


def _key(*values) -> str:
    text = " ".join(str(value or "") for value in values).lower()
    return re.sub(r"[\s\W_]+", "", text)


def _dedupe(names, limit: int) -> list[str]:
    result, seen = [], set()
    for raw in names if isinstance(names, list) else []:
        name = str(raw or "").strip()
        if not name:
            continue
        key = _key(name)
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(name)
        if len(result) >= limit:
            break
    return result


# 同步是「读取成员/势力列表 → 计算 → 写回」的读改写流程；批量角色会并发保存，用进程内锁避免互相覆盖。
_SYNC_LOCK = threading.Lock()


def _find(rows, name: str, source: str):
    key = _key(name, source)
    return next((row for row in rows if _key(row.get("name"), row.get("source")) == key), None)


def _sync_character_links(engine, account_id: int, character_keys: list[tuple[str, str]]) -> list[dict]:
    """角色模板保存后同步势力成员，返回需要自动创建的势力。"""
    all_characters = character_db.list_owned_templates(engine, account_id)
    by_character = {_key(row["name"], row["source"]): row for row in all_characters}
    characters = []
    seen_characters = set()
    for name, source in character_keys:
        key = _key(name, source)
        row = by_character.get(key)
        if row and key not in seen_characters:
            seen_characters.add(key)
            characters.append(row)
    if not characters:
        return []
    factions = faction_db.list_owned_templates(engine, account_id)
    by_faction = {_key(row["name"], row["source"]): row for row in factions}
    missing, seen_missing = [], set()
    for character in characters:
        name = str(character.get("name") or "").strip()
        source = str(character.get("source") or "").strip()
        if not name:
            continue
        wanted = [item for item in (character.get("factions") or []) if str(item or "").strip()]
        wanted_keys = {_key(item) for item in wanted}
        # 从不再归属的同作品势力成员里移除，所在势力对应同作品（忽略标点/空格差异）。
        for faction in factions:
            if _key(faction.get("source")) != _key(source):
                continue
            if _key(faction.get("name")) in wanted_keys:
                continue
            members = list(faction.get("members") or [])
            if any(_key(member) == _key(name) for member in members):
                updated = [member for member in members if _key(member) != _key(name)]
                if faction_db.set_members(engine, account_id, faction["id"], updated):
                    faction["members"] = updated
        # 加入当前所有所属势力；缺失的势力返回给调用方发起创建任务。
        for faction_name in wanted:
            faction = by_faction.get(_key(faction_name, source))
            if faction is None:
                key = _key(faction_name, source)
                if key not in seen_missing:
                    seen_missing.add(key)
                    missing.append({"name": faction_name, "source": source,
                                    "genre": character.get("genre") or ""})
                continue
            members = list(faction.get("members") or [])
            if not any(_key(member) == _key(name) for member in members):
                updated = [*members, name]
                if faction_db.set_members(engine, account_id, faction["id"], updated):
                    faction["members"] = updated
    return missing


def _sync_faction_links(engine, account_id: int, faction_keys: list[tuple[str, str]]) -> None:
    """势力模板保存后双向同步：AI 成员补到角色势力栏，并按同作品角色势力栏补全成员。"""
    all_factions = faction_db.list_owned_templates(engine, account_id)
    by_faction = {_key(row["name"], row["source"]): row for row in all_factions}
    targets, seen_targets = [], set()
    for name, source in faction_keys:
        key = _key(name, source)
        row = by_faction.get(key)
        if row and key not in seen_targets:
            seen_targets.add(key)
            targets.append(row)
    if not targets:
        return
    characters = character_db.list_owned_templates(engine, account_id)
    for faction in targets:
        faction_name = str(faction.get("name") or "").strip()
        source = str(faction.get("source") or "").strip()
        if not faction_name:
            continue
        members = list(faction.get("members") or [])
        same_work = [character for character in characters
                     if _key(character.get("source")) == _key(source)]
        by_member_name = {_key(character.get("name")): character for character in same_work}
        # AI 给出的成员如果已有角色模板，则把该势力补进角色档案。
        for member in members:
            character = by_member_name.get(_key(member))
            if character is None:
                continue
            current = list(character.get("factions") or [])
            if any(_key(item) == _key(faction_name) for item in current):
                continue
            updated_factions = _dedupe([*current, faction_name], 8)
            if character_db.set_template_factions(engine, account_id, character["id"], updated_factions):
                character["factions"] = updated_factions
        # 同作品角色模板的势力栏里提到该势力时，自动加入成员。
        derived = [character["name"] for character in same_work
                   if any(_key(item) == _key(faction_name)
                          for item in (character.get("factions") or []))]
        merged = _dedupe([*members, *derived], 60)
        if [_key(item) for item in merged] != [_key(item) for item in members]:
            if faction_db.set_members(engine, account_id, faction["id"], merged):
                faction["members"] = merged


def _remove_character_links(engine, account_id: int, name: str, source: str) -> None:
    """删除角色模板后，把它从同作品势力成员档案中移除。"""
    for faction in faction_db.list_owned_templates(engine, account_id):
        if _key(faction.get("source")) != _key(source):
            continue
        members = list(faction.get("members") or [])
        updated = [member for member in members if _key(member) != _key(name)]
        if len(updated) != len(members):
            faction_db.set_members(engine, account_id, faction["id"], updated)


def _remove_faction_links(engine, account_id: int, name: str, source: str) -> None:
    """删除势力模板后，把该势力从同作品角色档案的势力栏里移除。"""
    for character in character_db.list_owned_templates(engine, account_id):
        if _key(character.get("source")) != _key(source):
            continue
        current = list(character.get("factions") or [])
        updated = [item for item in current if _key(item) != _key(name)]
        if len(updated) != len(current):
            character_db.set_template_factions(engine, account_id, character["id"], updated)


def sync_character_links(engine, account_id: int, character_keys: list[tuple[str, str]]) -> list[dict]:
    with _SYNC_LOCK:
        return _sync_character_links(engine, account_id, character_keys)


def sync_faction_links(engine, account_id: int, faction_keys: list[tuple[str, str]]) -> None:
    with _SYNC_LOCK:
        _sync_faction_links(engine, account_id, faction_keys)


def remove_character_links(engine, account_id: int, name: str, source: str) -> None:
    with _SYNC_LOCK:
        _remove_character_links(engine, account_id, name, source)


def remove_faction_links(engine, account_id: int, name: str, source: str) -> None:
    with _SYNC_LOCK:
        _remove_faction_links(engine, account_id, name, source)


async def create_faction_template(engine, account_id: int, name: str, source: str, genre: str,
                                  payload: WritingInput, cut_in_goal: str = "综合",
                                  faction_info: str = "", auto_created: bool = False) -> dict:
    goal = str(cut_in_goal or "").strip() or "综合"
    info = str(faction_info or "").strip()
    if auto_created and not info:
        info = "由角色模板分析自动发现并创建，请根据公开设定整理完整势力结构。"
    prompt = f"请整理《{source or '未注明作品'}》中的势力「{name}」"
    if goal != "综合":
        prompt += f"，重点分析{goal}"
    if info:
        prompt += f"。补充信息：{info}"
    prompt += "，补全势力模板。"
    context = {
        "name": name,
        "source": source,
        "faction_info": info,
        "cut_in_goal": goal,
        "messages": [{"role": "user", "content": prompt}],
        "template": None,
    }
    emit_generation_event("status", message=f"正在整理势力模板「{name}」…")
    artifact = await generate(agents.FACTION_TEMPLATE_CHAT, context, payload)
    template = artifact.template.model_dump(mode="json") if artifact.template else None
    if not template:
        raise HTTPException(502, "模型没有返回势力模板，未保存")
    template["name"] = name
    template["source"] = source
    if not template.get("genre"):
        template["genre"] = genre
    emit_generation_event("status", message=f"正在保存势力「{name}」并关联同作品角色…")
    _, created, updated = await run_in_threadpool(
        faction_db.save_templates, engine, account_id, [template])
    await run_in_threadpool(sync_faction_links, engine, account_id, [(name, source)])
    rows = await run_in_threadpool(faction_db.list_owned_templates, engine, account_id)
    saved = next((row for row in rows if _key(row["name"], row["source"]) == _key(name, source)), None)
    return {"template": saved, "created": created, "updated": updated, "reply": artifact.reply}


def start_missing_faction_tasks(engine, account_id: int, missing: list[dict],
                                payload: WritingInput | None = None) -> list[str]:
    """为角色档案里提到但势力模板库不存在的势力发起后台创建任务（任务中心可见）。"""
    model = getattr(payload, "model", None)
    thinking = getattr(payload, "thinking", None)
    started, seen = [], set()
    for spec in missing:
        name = str(spec.get("name") or "").strip()
        source = str(spec.get("source") or "").strip()
        if not name or name == "散人":
            continue
        digest = hashlib.sha1(f"{source}\0{name}".encode("utf-8")).hexdigest()[:40]
        key = f"faction-template:auto:{digest}"
        if key in seen:
            continue
        seen.add(key)
        title = f"势力模板创建 · {name}" + (f"（{source}）" if source else "")
        request = {"auto_created": True, "name": name, "source": source,
                   "genre": spec.get("genre") or "", "model": model, "thinking": thinking}
        job = generation_jobs.store.start(
            account_id=account_id, key=key, kind="faction_template", title=title, request=request,
            operation=retry_operation(
                lambda n=name, s=source, g=spec.get("genre") or "": create_faction_template(
                    engine, account_id, n, s, g, WritingInput(model=model, thinking=thinking),
                    auto_created=True)))
        started.append(job.id)
    return started
