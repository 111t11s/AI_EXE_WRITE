"""Canon ledger v1: candidate extraction from existing progress/facts and L0 checks.

The ledger is intentionally separate from narrative prose.  Extraction only
creates candidates; a candidate must be confirmed before deterministic rules
use it as objective canon.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import delete, func, insert, select, update

from api.character_progress import body_hash
from api.novel_tables import tables
from db.canon_assertions import canon_assertion
from db.character_progress import character_progress

ORIGINS = {"blueprint", "outline", "summary", "progress", "fact", "chapter", "manual"}
VALIDITY_KINDS = {"fact", "belief", "rumor", "plan"}
STATUSES = {"candidate", "established", "superseded", "rejected"}
FACT_ENTITY_TYPES = {"item": "item", "promise": "promise", "timeline": "timeline",
                     "term": "term", "number": "fact", "other": "fact"}
DEAD_MARKERS = re.compile(r"(身亡|死亡|已死|死了|气绝|殒命|丧命|亡故|身死|陨落|战死|死去|被杀|遇害)")
ALIVE_MARKERS = re.compile(r"(活着|存活|生还|获救|还活着|活了下来|醒来|尚在|仍在|未死|没死|假死)")
NEGATED_DEATH = re.compile(r"(未死|没死|假死|未亡|死不了|并没有死|没有死)")
MEMORY_MARKERS = re.compile(
    r"(回忆|回想起|想起|梦中|梦见|梦到|幻象|幻觉|幻影|影子|魂魄|灵魂|鬼魂|亡灵|遗像|照片|画像|"
    r"遗物|生前|信中|信里|遗书|日记|录音|转述|传闻|听说|提及|提到|仿佛|好像)")
CLOSED_DEADLINES = {"已结清", "已取消", "完成", "completed", "closed", "settled", "cancelled", "canceled", "done"}
STRUCTURED_ATTRIBUTES = {"owner", "holder", "quantity", "count", "deadline_chapter", "deadline_at",
                         "gender", "name", "identity", "location"}
OBJECTIVE_ATTRIBUTES = {"life_status"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json_value(value):
    """Accept a list/dict or a JSON string from legacy JSON text columns."""
    if isinstance(value, (list, dict)):
        return value
    if not value:
        return []
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value


def assertion_fingerprint(project_id, entity_type, entity_key, attribute, value,
                          valid_from_chapter, source_chapter_id, origin, validity_kind) -> str:
    payload = [int(project_id), entity_type, entity_key, attribute, str(value or ""),
               valid_from_chapter, source_chapter_id, origin, validity_kind]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8")).hexdigest()


def assertion_payload(project_id, *, entity_type, entity_key, entity_name, attribute, value,
                      valid_from_chapter=None, valid_to_chapter=None, source_chapter_id=None,
                      source_quote="", origin="manual", validity_kind="fact",
                      status="candidate", confidence=1.0, supersedes_id=None) -> dict:
    return {
        "project_id": int(project_id), "entity_type": entity_type, "entity_key": str(entity_key),
        "entity_name": entity_name or "", "attribute": attribute, "value": str(value or ""),
        "valid_from_chapter": valid_from_chapter, "valid_to_chapter": valid_to_chapter,
        "source_chapter_id": source_chapter_id, "source_quote": source_quote or "",
        "origin": origin, "validity_kind": validity_kind, "status": status,
        "confidence": float(confidence), "supersedes_id": supersedes_id,
        "fingerprint": assertion_fingerprint(project_id, entity_type, str(entity_key), attribute,
                                             value, valid_from_chapter, source_chapter_id, origin,
                                             validity_kind),
    }


def _public(row) -> dict:
    keys = ("id", "project_id", "entity_type", "entity_key", "entity_name", "attribute", "value",
            "valid_from_chapter", "valid_to_chapter", "source_chapter_id", "source_quote", "origin",
            "validity_kind", "status", "confidence", "supersedes_id", "fingerprint")
    data = {key: row[key] for key in keys if key in row}
    if data.get("confidence") is not None:
        data["confidence"] = round(float(data["confidence"]), 3)
    return data


def list_assertions(connection, project_id, *, status=None, validity_kind=None, entity_type=None,
                    entity_key=None, limit=100, offset=0):
    statement = select(canon_assertion).where(canon_assertion.c.project_id == project_id)
    if status:
        statement = statement.where(canon_assertion.c.status == status)
    if validity_kind:
        statement = statement.where(canon_assertion.c.validity_kind == validity_kind)
    if entity_type:
        statement = statement.where(canon_assertion.c.entity_type == entity_type)
    if entity_key:
        statement = statement.where(canon_assertion.c.entity_key == str(entity_key))
    total = connection.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = connection.execute(statement.order_by(canon_assertion.c.id).offset(offset).limit(limit)).mappings().all()
    return {"items": [_public(row) for row in rows], "total": int(total), "limit": limit, "offset": offset,
            "has_more": offset + limit < total}


def get_assertion(connection, assertion_id):
    row = connection.execute(select(canon_assertion).where(canon_assertion.c.id == assertion_id)).mappings().first()
    return dict(row) if row else None


def ensure_source_quote(connection, project_id, source_chapter_id, source_quote) -> None:
    if source_chapter_id is None:
        return
    chapter = tables["novel_chapter"]
    row = connection.execute(select(chapter.c.project_id, chapter.c.content).where(
        chapter.c.id == source_chapter_id)).mappings().first()
    if not row or int(row["project_id"]) != int(project_id):
        raise HTTPException(422, "证据来源章节不属于这本小说")
    if not (source_quote or "").strip():
        raise HTTPException(422, "提供证据章节时必须同时提供正文原句")
    if source_quote not in (row.get("content") or ""):
        raise HTTPException(422, "证据原句无法在来源章节正文中逐字匹配")


def create_assertion(connection, project_id, payload: dict) -> dict:
    if payload.get("origin", "manual") not in ORIGINS:
        raise HTTPException(422, "未知的断言来源")
    if payload.get("validity_kind", "fact") not in VALIDITY_KINDS:
        raise HTTPException(422, "未知的断言有效性类型")
    if payload.get("status", "established") not in STATUSES:
        raise HTTPException(422, "未知的断言状态")
    ensure_source_quote(connection, project_id, payload.get("source_chapter_id"),
                        payload.get("source_quote", ""))
    value = assertion_payload(project_id, **{key: value for key, value in payload.items()
                                             if key not in {"project_id", "fingerprint"}})
    duplicate = connection.scalar(select(canon_assertion.c.id).where(
        canon_assertion.c.project_id == project_id,
        canon_assertion.c.fingerprint == value["fingerprint"]))
    if duplicate:
        raise HTTPException(409, "相同的正典断言已存在")
    result = connection.execute(insert(canon_assertion).values(**value))
    return _public(get_assertion(connection, result.lastrowid))


def set_status(connection, assertion: dict, status: str) -> dict:
    if status not in STATUSES:
        raise HTTPException(422, "未知的断言状态")
    connection.execute(update(canon_assertion).where(
        canon_assertion.c.id == assertion["id"]).values(status=status))
    return _public(get_assertion(connection, assertion["id"]))


def classify_life_status(text: str) -> str | None:
    text = text or ""
    if not text.strip():
        return None
    negated = NEGATED_DEATH.search(text)
    if negated:
        return "alive" if ALIVE_MARKERS.search(text) else None
    if DEAD_MARKERS.search(text):
        return "dead"
    if ALIVE_MARKERS.search(text):
        return "alive"
    return None


def _evidence_quote(evidence) -> str:
    value = _json_value(evidence)
    if isinstance(value, list):
        quotes = [str(quote).strip() for quote in value if str(quote).strip()]
        return quotes[0] if quotes else ""
    return str(value or "")


def _chapter_map(connection, project_id) -> dict[int, dict]:
    chapter = tables["novel_chapter"]
    rows = connection.execute(select(chapter.c.id, chapter.c.chapter_number, chapter.c.content).where(
        chapter.c.project_id == project_id).order_by(chapter.c.chapter_number)).mappings().all()
    return {int(row["chapter_number"]): {"id": int(row["id"]), "content": row["content"] or ""} for row in rows}


def extract_candidates(engine, project_id: int) -> dict:
    """Create candidate assertions from current character progress and active facts."""
    project_id = int(project_id)
    with engine.begin() as connection:
        chapter_rows = _chapter_map(connection, project_id)
        character_rows = connection.execute(select(
            tables["novel_character"].c.id, tables["novel_character"].c.name).where(
            tables["novel_character"].c.project_id == project_id)).mappings().all()
        characters = {int(row["id"]): row["name"] for row in character_rows}
        progress_rows = connection.execute(select(
            character_progress.c.id, character_progress.c.chapter_id, character_progress.c.character_id,
            character_progress.c.actions, character_progress.c.current_state, character_progress.c.relationships,
            character_progress.c.evidence, character_progress.c.content_hash,
            tables["novel_chapter"].c.chapter_number, tables["novel_chapter"].c.content).select_from(
            character_progress.join(tables["novel_chapter"], character_progress.c.chapter_id ==
                                    tables["novel_chapter"].c.id)).where(
            character_progress.c.project_id == project_id,
            tables["novel_chapter"].c.project_id == project_id).order_by(
            tables["novel_chapter"].c.chapter_number, character_progress.c.id)).mappings().all()
        fact_rows = connection.execute(select(tables["novel_fact"]).where(
            tables["novel_fact"].c.project_id == project_id,
            tables["novel_fact"].c.status == "active").order_by(tables["novel_fact"].c.id)).mappings().all()

        candidates = []

        def add(**values):
            candidates.append(assertion_payload(project_id, **values))

        checked_progress = stale_progress = 0
        for row in progress_rows:
            checked_progress += 1
            content = row.get("content") or ""
            if row.get("content_hash") != body_hash(content):
                stale_progress += 1
                continue
            character_id = int(row["character_id"])
            name = characters.get(character_id, f"人物 {character_id}")
            chapter_number = int(row["chapter_number"])
            evidence = _json_value(row.get("evidence"))
            quote = _evidence_quote(evidence)
            common = dict(entity_type="character", entity_key=str(character_id), entity_name=name,
                          valid_from_chapter=chapter_number, source_chapter_id=int(row["chapter_id"]),
                          source_quote=quote, origin="progress", validity_kind="fact", status="candidate",
                          confidence=0.65)
            add(attribute="current_state", value=row.get("current_state") or "", **common)
            add(attribute="presence", value="present", **{**common, "status": "established", "confidence": 0.8})
            status = classify_life_status(" ".join(str(row.get(key) or "") for key in (
                "current_state", "actions", "relationships")))
            if status:
                add(attribute="life_status", value=status, **common)

        for fact in fact_rows:
            category = fact.get("category") or "other"
            entity_type = FACT_ENTITY_TYPES.get(category, "fact")
            first = fact.get("first_chapter")
            chapter = chapter_rows.get(int(first)) if first is not None else None
            quote = (fact.get("known") or fact.get("value") or "").strip()
            add(entity_type=entity_type, entity_key=fact.get("name") or f"fact:{fact['id']}",
                entity_name=fact.get("name") or "", attribute=category, value=fact.get("value") or "",
                valid_from_chapter=int(first) if first is not None else None,
                source_chapter_id=chapter["id"] if chapter else None, source_quote=quote,
                origin="fact", validity_kind="fact", status="candidate", confidence=0.6)

        existing = set(connection.execute(select(canon_assertion.c.fingerprint).where(
            canon_assertion.c.project_id == project_id)).scalars().all())
        fresh = []
        seen = set()
        for row in candidates:
            fingerprint = row["fingerprint"]
            if fingerprint in existing or fingerprint in seen:
                continue
            seen.add(fingerprint)
            fresh.append(row)
        if fresh:
            connection.execute(insert(canon_assertion), fresh)
        total = connection.scalar(select(func.count()).select_from(canon_assertion).where(
            canon_assertion.c.project_id == project_id)) or 0
    return {"project_id": project_id, "chapters_scanned": len(chapter_rows),
            "progress_rows": checked_progress, "stale_progress_rows": stale_progress,
            "facts_scanned": len(fact_rows), "candidates_created": len(fresh),
            "candidates_existing": len(candidates) - len(fresh), "assertions_total": int(total)}


def chapter_entity_index(engine, project_id: int) -> dict[str, list[str]]:
    """Build a chapter -> entity index for cross-chapter dependency invalidation."""
    project_id = int(project_id)
    index: dict[int, set[str]] = defaultdict(set)
    chapter = tables["novel_chapter"]
    progress = character_progress
    with engine.connect() as connection:
        for row in connection.execute(select(
                progress.c.chapter_id, progress.c.character_id, progress.c.content_hash,
                chapter.c.content).select_from(progress.join(
                chapter, progress.c.chapter_id == chapter.c.id)).where(
                progress.c.project_id == project_id, chapter.c.project_id == project_id)).mappings().all():
            if row["content_hash"] == body_hash(row.get("content") or ""):
                index[int(row["chapter_id"])].add(f"character:{int(row['character_id'])}")
        for row in connection.execute(select(
                canon_assertion.c.source_chapter_id, canon_assertion.c.entity_type,
                canon_assertion.c.entity_key).where(
                canon_assertion.c.project_id == project_id,
                canon_assertion.c.source_chapter_id.is_not(None))).mappings().all():
            index[int(row["source_chapter_id"])].add(f"{row['entity_type']}:{row['entity_key']}")
    return {str(chapter_id): sorted(entities) for chapter_id, entities in index.items() if entities}


def chapter_plan_precheck(engine, chapter_id: int) -> dict:
    """Pre-draft deterministic gate: do not write a chapter plan that contradicts confirmed canon."""
    chapter = tables["novel_chapter"]
    with engine.connect() as connection:
        row = connection.execute(select(
            chapter.c.project_id, chapter.c.chapter_number, chapter.c.title,
            chapter.c.summary).where(chapter.c.id == chapter_id)).mappings().first()
        if not row:
            raise HTTPException(404, "章节不存在")
        project_id = int(row["project_id"])
        assertions = [dict(item) for item in connection.execute(select(canon_assertion).where(
            canon_assertion.c.project_id == project_id,
            canon_assertion.c.status == "established",
            canon_assertion.c.validity_kind == "fact")).mappings().all()]
        characters = {str(item["id"]): item for item in connection.execute(select(
            tables["novel_character"].c.id, tables["novel_character"].c.name).where(
            tables["novel_character"].c.project_id == project_id)).mappings().all()}
    plan_text = f"{row.get('title') or ''} {row.get('summary') or ''}"
    chapter_number = int(row["chapter_number"])
    if not assertions:
        return {"project_id": project_id, "chapter_id": int(chapter_id),
                "chapter_number": chapter_number, "initialized": False, "passed": True,
                "issues": [], "reason": "正典账本尚未初始化，章前预检跳过"}
    issues = []
    memory = bool(MEMORY_MARKERS.search(plan_text))
    death_by_character = defaultdict(list)
    for item in assertions:
        if item.get("entity_type") == "character" and item.get("attribute") == "life_status" \
                and str(item.get("value") or "").strip().lower() == "dead":
            death_by_character[str(item.get("entity_key"))].append(item)
    for entity_key, deaths in death_by_character.items():
        character = characters.get(str(entity_key)) or {}
        name = character.get("name") or deaths[0].get("entity_name") or entity_key
        if name not in plan_text or memory:
            continue
        for death in deaths:
            death_chapter = death.get("valid_from_chapter")
            if death_chapter is None or int(death_chapter) >= chapter_number:
                continue
            if death.get("valid_to_chapter") is not None and int(death["valid_to_chapter"]) < chapter_number:
                continue
            issues.append({"rule_id": "PLAN.CANON.DEAD_CHARACTER", "level": "fix",
                           "message": f"{name} 已在第 {death_chapter} 章被确认死亡，"
                                      f"第 {chapter_number} 章计划仍让其出场（无回忆/幻象等标记）",
                           "assertion_ids": [death.get("id")]})
            break
    # Explicit overdue deadlines only block when the plan names the same subject.
    deadline_by_entity = defaultdict(list)
    closed = set()
    for item in assertions:
        key = (item.get("entity_type"), str(item.get("entity_key")))
        if item.get("attribute") in {"deadline_chapter", "deadline_at"}:
            deadline_by_entity[key].append(item)
        if item.get("attribute") in {"deadline_status", "deadline_closed"} and \
                str(item.get("value") or "").strip().lower() in CLOSED_DEADLINES:
            closed.add(key)
    for key, rows in deadline_by_entity.items():
        if key in closed:
            continue
        for item in rows:
            try:
                due = int(str(item.get("value") or "").strip())
            except ValueError:
                continue
            label = item.get("entity_name") or item.get("entity_key") or ""
            if due < chapter_number and label and label in plan_text:
                issues.append({"rule_id": "PLAN.CANON.DEADLINE_OVERDUE", "level": "fix",
                               "message": f"{label} 的期限已在第 {due} 章到期，"
                                          f"第 {chapter_number} 章计划仍在推进该未结事项",
                               "assertion_ids": [item.get("id")]})
    return {"project_id": project_id, "chapter_id": int(chapter_id),
            "chapter_number": chapter_number, "initialized": True, "passed": not issues,
            "issues": issues}


def _objective(row) -> bool:
    return row.get("status") == "established" and row.get("validity_kind") == "fact"


def _finding(rule_id, level, chapter, title, detail, assertion_ids, evidence):
    return {"rule_id": rule_id, "level": level, "chapter": chapter, "title": title,
            "detail": detail, "assertion_ids": assertion_ids, "evidence": evidence}


def _evidence_item(row) -> dict:
    return {"assertion_id": row.get("id"), "chapter": row.get("valid_from_chapter"),
            "quote": row.get("source_quote") or ""}


def _overlap(a, b) -> bool:
    a_start = a.get("valid_from_chapter") or 0
    b_start = b.get("valid_from_chapter") or 0
    a_end = a.get("valid_to_chapter")
    b_end = b.get("valid_to_chapter")
    if a_start == b_start:
        return True
    if a_end is None or b_end is None:
        return False
    return a_start <= b_end and b_start <= a_end


def deterministic_findings(assertions, progress_rows, characters, chapters) -> list[dict]:
    findings = []
    objective = [row for row in assertions if _objective(row)]
    by_character = defaultdict(list)
    for row in objective:
        if row.get("entity_type") == "character" and row.get("attribute") == "life_status":
            by_character[str(row.get("entity_key"))].append(row)

    # L0 death rule: a confirmed death followed by a later chapter's character-progress row.
    max_chapter = max((row.get("chapter_number") or 0 for row in progress_rows), default=0)
    for char_key, deaths in by_character.items():
        for death in deaths:
            if str(death.get("value") or "").strip().lower() != "dead":
                continue
            death_chapter = int(death.get("valid_from_chapter") or 0)
            for progress in progress_rows:
                if str(progress.get("character_id")) != str(char_key):
                    continue
                later = int(progress.get("chapter_number") or 0)
                if later <= death_chapter:
                    continue
                if death.get("valid_to_chapter") is not None and later > int(death["valid_to_chapter"]):
                    continue
                # A confirmed later status transition (e.g. resurrection) supersedes the old death.
                if any(str(row.get("entity_key")) == char_key and str(row.get("attribute")) == "life_status"
                       and str(row.get("value") or "").lower() == "alive"
                       and death_chapter < int(row.get("valid_from_chapter") or 0) <= later
                       for row in objective):
                    continue
                text = " ".join(str(progress.get(key) or "") for key in (
                    "actions", "current_state", "relationships", "evidence"))
                if MEMORY_MARKERS.search(text):
                    continue
                name = death.get("entity_name") or progress.get("character_name") or char_key
                later_text = (progress.get("actions") or progress.get("current_state") or
                              progress.get("evidence") or "")
                findings.append(_finding(
                    "L0.CANON.DEAD_APPEARS_LATER", "fix", later, "死亡后出场",
                    f"{name} 在第 {death_chapter} 章被确认为死亡，但第 {later} 章仍有人物进展："
                    f"{str(later_text)[:120]}",
                    [death.get("id")], [_evidence_item(death)] + [{
                        "chapter": later, "quote": _evidence_quote(progress.get("evidence"))
                    }]))

    # L0 simultaneous conflict for structured entity attributes.
    groups = defaultdict(list)
    for row in objective:
        if row.get("attribute") in STRUCTURED_ATTRIBUTES:
            groups[(row.get("entity_type"), str(row.get("entity_key")), row.get("attribute"))].append(row)
    rule_ids = {"owner": "L0.ITEM.OWNER_CONFLICT", "holder": "L0.ITEM.OWNER_CONFLICT",
                "quantity": "L0.ITEM.QUANTITY_CONFLICT", "count": "L0.ITEM.QUANTITY_CONFLICT",
                "deadline_chapter": "L0.DEADLINE.CONFLICT", "deadline_at": "L0.DEADLINE.CONFLICT",
                "gender": "L0.IDENTITY.CONFLICT", "name": "L0.IDENTITY.CONFLICT",
                "identity": "L0.IDENTITY.CONFLICT"}
    for (entity_type, entity_key, attribute), rows in groups.items():
        for index, first in enumerate(rows):
            for second in rows[index + 1:]:
                if str(first.get("value") or "") == str(second.get("value") or ""):
                    continue
                if not _overlap(first, second):
                    continue
                name = first.get("entity_name") or second.get("entity_name") or entity_key
                rule = rule_ids.get(attribute, "L0.CANON.SIMULTANEOUS_CONFLICT")
                findings.append(_finding(
                    rule, "fix", max(int(first.get("valid_from_chapter") or 0),
                                     int(second.get("valid_from_chapter") or 0)) or None,
                    f"{name} 的 {attribute} 同时存在两个值",
                    f"{name} 的 {attribute} 在同章/重叠区间同时为「{first.get('value')}」与"
                    f"「{second.get('value')}」，需确定唯一正典值。",
                    [first.get("id"), second.get("id")],
                    [_evidence_item(first), _evidence_item(second)]))

    # L0 identity rule against the character profile.
    profile = {str(row["id"]): row for row in characters}
    for row in objective:
        if row.get("entity_type") != "character" or row.get("attribute") not in {"gender", "name"}:
            continue
        char = profile.get(str(row.get("entity_key")))
        if not char:
            continue
        expected = char.get(row["attribute"])
        if expected is not None and str(expected).strip() != str(row.get("value") or "").strip():
            findings.append(_finding(
                "L0.CANON.IDENTITY_PROFILE_MISMATCH", "fix", row.get("valid_from_chapter"),
                "人物身份与档案不符",
                f"{char.get('name') or row.get('entity_name')} 的 {row.get('attribute')} 正典值为"
                f"「{row.get('value')}」，人物档案为「{expected}」。",
                [row.get("id")], [_evidence_item(row)]))

    # L0 deadline rule for explicit deadline_chapter/deadline_at assertions.
    latest = max((int(row.get("chapter_number") or 0) for row in chapters), default=0)
    deadlines = defaultdict(list)
    closures = defaultdict(bool)
    for row in objective:
        if row.get("attribute") in {"deadline_chapter", "deadline_at"}:
            deadlines[(row.get("entity_type"), str(row.get("entity_key")))].append(row)
        if row.get("attribute") in {"deadline_status", "deadline_closed"} and \
                str(row.get("value") or "").strip().lower() in CLOSED_DEADLINES:
            closures[(row.get("entity_type"), str(row.get("entity_key")))] = True
    for (entity_type, entity_key), rows in deadlines.items():
        for row in rows:
            try:
                due = int(str(row.get("value") or "").strip())
            except ValueError:
                continue
            if latest > due and not closures[(entity_type, entity_key)]:
                findings.append(_finding(
                    "L0.CANON.DEADLINE_OVERDUE", "fix", latest, "期限已过仍未结清",
                    f"{row.get('entity_name') or entity_key} 的期限在第 {due} 章到期，当前已写到第 {latest} 章，"
                    "但没有已确认的结清/取消断言。",
                    [row.get("id")], [_evidence_item(row)]))

    # Deduplicate by rule + chapter + assertions.
    unique, keys = [], set()
    for row in findings:
        key = (row["rule_id"], row.get("chapter"), tuple(row.get("assertion_ids") or []))
        if key in keys:
            continue
        keys.add(key)
        unique.append(row)
    unique.sort(key=lambda row: (int(row.get("chapter") or 0), row.get("rule_id") or ""))
    return unique


def canon_health(engine, project_id: int) -> dict:
    """Read the ledger and run deterministic L0 rules; explicit 'uninitialized' when empty."""
    project_id = int(project_id)
    with engine.connect() as connection:
        assertion_rows = [dict(row) for row in connection.execute(select(canon_assertion).where(
            canon_assertion.c.project_id == project_id)).mappings().all()]
        progress_rows = []
        progress = character_progress
        chapter = tables["novel_chapter"]
        people = tables["novel_character"]
        for row in connection.execute(select(
                progress.c.character_id, progress.c.actions, progress.c.current_state,
                progress.c.relationships, progress.c.evidence, progress.c.content_hash,
                chapter.c.chapter_number, chapter.c.content, people.c.name.label("character_name")).select_from(
                progress.join(chapter, progress.c.chapter_id == chapter.c.id).join(
                    people, progress.c.character_id == people.c.id)).where(
                progress.c.project_id == project_id, chapter.c.project_id == project_id,
                people.c.project_id == project_id)).mappings().all():
            if row.get("content_hash") != body_hash(row.get("content") or ""):
                continue
            progress_rows.append({**dict(row), "evidence": _evidence_quote(row.get("evidence"))})
        characters = [dict(row) for row in connection.execute(select(
            people.c.id, people.c.name, people.c.gender).where(
            people.c.project_id == project_id)).mappings().all()]
        chapters = [{"chapter_number": row["chapter_number"]} for row in connection.execute(select(
            chapter.c.chapter_number).where(chapter.c.project_id == project_id)).mappings().all()]
    findings = deterministic_findings(assertion_rows, progress_rows, characters, chapters)
    initialized = bool(assertion_rows)
    if not initialized:
        findings.insert(0, _finding(
            "CANON.UNINITIALIZED", "note", None, "正典账本未初始化",
            "尚未初始化正典账本，死亡/物品/期限等 L0 确定性规则暂不可用；可运行正典回填生成候选断言。", [], []))
    counts = {
        "assertion_count": len(assertion_rows),
        "established_count": sum(1 for row in assertion_rows if row.get("status") == "established"),
        "candidate_count": sum(1 for row in assertion_rows if row.get("status") == "candidate"),
        "rule_count": len(findings),
    }
    return {"project_id": project_id, "initialized": initialized, **counts, "findings": findings,
            "checked_at": utc_now()}
