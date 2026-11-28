import pytest
from sqlalchemy import select

from db import entity_reviews as review_db
from db import consistency_approvals as consistency_db
from db.accounts import account
from test_character_generation import novel  # noqa: F401 - pytest fixture


def _account_id(engine):
    with engine.begin() as connection:
        return connection.scalar(select(account.c.id).where(account.c.username == "writer"))


def test_approval_center_lists_pending_entities_across_projects(novel):
    project, engine, client = novel["project"], novel["engine"], novel["client"]
    headers = novel["headers"]["writer"]
    chapter = novel["create"](
        "chapters", project_id=project, volume_id=novel["volume"], chapter_number=12,
        title="新来客", summary="新角色出现", status="draft",
        content="顾临舟站在渡口，自称灰潮商会的账房。")
    review_db.save_reviews(engine, _account_id(engine), project, [{
        "entity_type": "character", "chapter_id": chapter, "name": "顾临舟",
        "details": {"role": "账房", "summary": "灰潮商会的账房"},
        "evidence": [{"chapter_id": chapter, "chapter_number": 12, "quote": "顾临舟站在渡口"}],
    }])

    response = client.get("/api/v1/approvals", headers=headers)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["counts"]["entity_reviews"] == 1
    assert data["counts"]["total"] == 1
    item = data["entity_reviews"][0]
    assert item["name"] == "顾临舟" and item["project_title"] == "寻脉"
    assert item["chapter_number"] == 12 and item["details"]["role"] == "账房"


def test_approval_center_lists_and_rejects_consistency_issues(novel):
    project, engine, client = novel["project"], novel["engine"], novel["client"]
    headers = novel["headers"]["writer"]
    chapter = novel["create"](
        "chapters", project_id=project, volume_id=novel["volume"], chapter_number=13,
        title="公开遗产", summary="发现偏移", status="draft",
        content="大康看着废棚，没有解释。")
    consistency_db.save_issues(engine, _account_id(engine), project, "consistency-job-1", [{
        "title": "大康的状态与档案冲突", "category": "character", "severity": "minor",
        "explanation": "人物档案说明大康已死亡，正文却让他看守废棚。",
        "suggestion": "改为由活着的营地成员看管。",
        "evidence": [{"chapter_id": chapter, "quote": "大康看着废棚"}],
    }])
    response = client.get("/api/v1/approvals", headers=headers)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["counts"]["consistency_issues"] == 1
    issue = data["consistency_issues"][0]
    assert issue["project_title"] == "寻脉" and issue["chapter_numbers"] == [13]
    assert issue["issue"]["title"] == "大康的状态与档案冲突"

    rejected = client.post(f"/api/v1/approvals/consistency/{issue['id']}/status",
                           json={"status": "rejected"}, headers=headers)
    assert rejected.status_code == 200, rejected.text
    assert client.get("/api/v1/approvals", headers=headers).json()["counts"]["consistency_issues"] == 0
