"""Canon ledger v1: candidate extraction and deterministic L0 checks."""

import asyncio
import json

import pytest
from fastapi import HTTPException
from sqlalchemy import text

from api import canon_ledger, novel_writing_api
from api.character_progress import body_hash
from db.character_progress import character_progress
from test_character_generation import novel  # noqa: F401 - shared fixture


@pytest.fixture
def ledger(novel):
    data = novel
    create = data["create"]
    character = create("characters", project_id=data["project"], name="林川", role="主角",
                       summary="谨慎的寻脉者", gender="男")
    contents = {
        1: "林川已经死在渡口。",
        2: "林川又出现在渡口，向舟客问路。",
    }
    chapter_ids = {}
    for number, content in contents.items():
        chapter_ids[number] = create(
            "chapters", project_id=data["project"], volume_id=data["volume"], chapter_number=number,
            title=f"行舟{number}", summary="渡口", content=content, status="draft")
    rows = [
        {"chapter_id": chapter_ids[1], "actions": "林川死在渡口", "current_state": "林川已经死亡",
         "relationships": "", "evidence": ["林川已经死在渡口。"]},
        {"chapter_id": chapter_ids[2], "actions": "林川又出现在渡口", "current_state": "林川在渡口向舟客问路",
         "relationships": "", "evidence": ["林川又出现在渡口，向舟客问路。"]},
    ]
    with data["engine"].begin() as connection:
        connection.execute(character_progress.insert(), [
            {"project_id": data["project"], "chapter_id": row["chapter_id"], "character_id": character,
             "content_hash": body_hash(contents[number]),
             "actions": row["actions"], "current_state": row["current_state"],
             "relationships": row["relationships"], "evidence": json.dumps(row["evidence"], ensure_ascii=False)}
            for number, row in zip((1, 2), rows)
        ])
    create("facts", project_id=data["project"], name="渡舟令", category="item",
           value="渡舟盟持有", first_chapter=1, known="渡舟令在渡舟盟")
    data.update(character=character, chapter_ids=chapter_ids)
    return data


def canon_path(data, suffix):
    return f'/api/v1/writing/projects/{data["project"]}/canon{suffix}'


def test_extract_candidates_and_l0_detects_death_after_appearance(ledger):
    data, client, headers = ledger, ledger["client"], ledger["headers"]["writer"]
    result = canon_ledger.extract_candidates(data["engine"], data["project"])
    assert result["progress_rows"] == 2 and result["facts_scanned"] == 1
    assert result["candidates_created"] >= 5
    assert result["candidates_existing"] == 0
    listing = client.get(canon_path(data, "/assertions?limit=500"), headers=headers)
    assert listing.status_code == 200, listing.text
    items = listing.json()["items"]
    assert any(row["entity_type"] == "item" and row["entity_key"] == "渡舟令" for row in items)
    assert any(row["attribute"] == "presence" and row["status"] == "established" for row in items)
    death = next(row for row in items if row["attribute"] == "life_status" and row["value"] == "dead")
    assert death["status"] == "candidate" and death["source_quote"] == "林川已经死在渡口。"

    confirmed = client.post(f'/api/v1/writing/canon/assertions/{death["id"]}/status',
                            json={"status": "established"}, headers=headers)
    assert confirmed.status_code == 200, confirmed.text
    check = client.get(canon_path(data, "/check"), headers=headers)
    assert check.status_code == 200, check.text
    payload = check.json()
    assert payload["initialized"] is True and payload["established_count"] >= 1
    assert any(row["rule_id"] == "L0.CANON.DEAD_APPEARS_LATER" and row["chapter"] == 2
               for row in payload["findings"])
    planned = data["create"](
        "chapters", project_id=data["project"], volume_id=data["volume"], chapter_number=3,
        title="渡口再会", summary="林川回到渡口，向舟客问路。", status="planned", content="")
    precheck = client.get(f"/api/v1/writing/chapters/{planned}/plan/precheck", headers=headers)
    assert precheck.status_code == 200, precheck.text
    assert precheck.json()["passed"] is False
    assert any(row["rule_id"] == "PLAN.CANON.DEAD_CHARACTER" for row in precheck.json()["issues"])
    with pytest.raises(HTTPException) as blocked:
        asyncio.run(novel_writing_api.enforce_chapter_plan_precheck(data["engine"], planned))
    assert blocked.value.status_code == 409 and "章前正典预检未通过" in blocked.value.detail
    memory = data["create"](
        "chapters", project_id=data["project"], volume_id=data["volume"], chapter_number=4,
        title="旧事重提", summary="林川的回忆里闪过渡口旧事。", status="planned", content="")
    allowed = client.get(f"/api/v1/writing/chapters/{memory}/plan/precheck", headers=headers)
    assert allowed.status_code == 200 and allowed.json()["passed"] is True
    health = client.get(f'/api/v1/writing/projects/{data["project"]}/health', headers=headers)
    assert health.status_code == 200, health.text
    report = health.json()
    assert any(row["kind"] == "canon" and "死亡后出场" in row["title"] for row in report["findings"])
    assert any(row["key"] == "canon" and row["level"] == "fix" for row in report["checks"])


def test_manual_assertions_validate_evidence_and_detect_structured_conflicts(ledger):
    data, client, headers = ledger, ledger["client"], ledger["headers"]["writer"]
    first = data["chapter_ids"][1]

    def add(**values):
        response = client.post(canon_path(data, "/assertions"), json=values, headers=headers)
        assert response.status_code == 201, response.text
        return response.json()

    bad = client.post(canon_path(data, "/assertions"), json={
        "entity_type": "item", "entity_key": "invalid", "attribute": "owner", "value": "甲",
        "source_chapter_id": first, "source_quote": "正文里没有这句话"}, headers=headers)
    assert bad.status_code == 422

    add(entity_type="item", entity_key="渡舟令", attribute="owner", value="甲", valid_from_chapter=1)
    add(entity_type="item", entity_key="渡舟令", attribute="owner", value="乙", valid_from_chapter=1)
    add(entity_type="item", entity_key="渡舟令", attribute="quantity", value="1", valid_from_chapter=1)
    add(entity_type="item", entity_key="渡舟令", attribute="quantity", value="2", valid_from_chapter=1)
    add(entity_type="promise", entity_key="七日之约", attribute="deadline_chapter", value="1",
        valid_from_chapter=1, entity_name="七日之约")
    # Beliefs are not objective canon and must not create an L0 conflict.
    add(entity_type="item", entity_key="渡舟令", attribute="owner", value="传闻甲", valid_from_chapter=1,
        validity_kind="rumor")
    add(entity_type="item", entity_key="渡舟令", attribute="owner", value="传闻乙", valid_from_chapter=1,
        validity_kind="rumor")

    check = client.get(canon_path(data, "/check"), headers=headers)
    assert check.status_code == 200, check.text
    rules = {row["rule_id"] for row in check.json()["findings"]}
    assert {"L0.ITEM.OWNER_CONFLICT", "L0.ITEM.QUANTITY_CONFLICT", "L0.CANON.DEADLINE_OVERDUE"} <= rules
    assert len([row for row in check.json()["findings"]
                if row["rule_id"] == "L0.ITEM.OWNER_CONFLICT"]) == 1
