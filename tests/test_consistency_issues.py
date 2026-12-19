"""Book-level issue lifecycle: dedupe, waive, gate and report limits."""

import asyncio
from types import SimpleNamespace

from api import generation_jobs
from api import novel_consistency_api as consistency_api
from api.writing_schemas import (ChapterEvidence, ConsistencyBasis, ConsistencyIssue,
                                 ConsistencyReport, WritingInput)
from agents import writing_agents as agents
from core.identity import AUTH_TOKEN
from test_character_generation import novel  # noqa: F401 - shared fixture
from test_consistency_generation import completed_report, report, selection  # noqa: F401 - shared fixtures


def issue():
    return ConsistencyIssue(
        severity="major", category="character", title="林川凭空造水",
        evidence=[ChapterEvidence(chapter_id=1, quote="林川凭空造出河流。")],
        basis=ConsistencyBasis(kind="character", record_id=1, field="abilities", quote="不能凭空造水"),
        explanation="人物档案禁止凭空造水。", suggestion="改为感知已有水脉。")


def test_report_keeps_more_than_thirty_issues():
    report = ConsistencyReport(verdict="drifted", summary="大量问题", issues=[issue()] * 31)
    assert len(report.issues) == 31


def test_final_book_reports_merge_by_issue_fingerprint():
    other = issue().model_copy(update={"title": "另一处林川凭空造水"})
    third = issue().model_copy(update={"title": "第三处林川凭空造水"})
    first = ConsistencyReport(verdict="drifted", summary="第一轮", issues=[issue(), other])
    second = ConsistencyReport(verdict="drifted", summary="第二轮", issues=[issue(), third])
    merged = consistency_api.merge_final_book_reports([first, second])
    assert len(merged.issues) == 3 and merged.audit_mode == "final" and merged.audit_passes == 2
    assert merged.verdict == "drifted"
    assert any("2 轮独立采样" in row for row in merged.limitations)


def test_issue_waiver_lifecycle_and_gate(selection):
    data = selection
    client, headers = data["client"], data["headers"]["writer"]
    generation_jobs.store.engine_factory = lambda: data["engine"]
    account_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
    token = headers["Authorization"].split()[1]

    async def run():
        token_context = AUTH_TOKEN.set(token)
        try:
            summary = await consistency_api.start_book_consistency(
                data["project"], WritingInput(), SimpleNamespace(id=account_id), data["engine"])
            job = generation_jobs.store.jobs[summary["id"]]
            result = await generation_jobs.store.wait(job)
            await generation_jobs.store.flush()
            return job, result
        finally:
            AUTH_TOKEN.reset(token_context)

    job, result = asyncio.run(run())
    assert job.request["book_scope"] is True
    path = f'/api/v1/writing/projects/{data["project"]}/consistency'
    listing = client.get(path + "/issues", headers=headers)
    assert listing.status_code == 200, listing.text
    payload = listing.json()
    assert payload["total"] == 1 and payload["items"][0]["severity"] == "major"
    assert payload["items"][0]["status"] == "open"
    issue_id = payload["items"][0]["id"]

    blocked = client.patch(f'/api/v1/projects/{data["project"]}', json={"status": "completed"}, headers=headers)
    assert blocked.status_code == 409 and "major" in blocked.json()["detail"]

    no_reason = client.post(f"{path}/issues/{issue_id}/status",
                            json={"status": "waived"}, headers=headers)
    assert no_reason.status_code == 422
    waived = client.post(f"{path}/issues/{issue_id}/status",
                         json={"status": "waived", "reason": "作者确认这是角色误信，不是客观真相"}, headers=headers)
    assert waived.status_code == 200, waived.text
    assert waived.json()["status"] == "waived" and waived.json()["waived_reason"]

    book = client.get(path + "/book", headers=headers)
    assert book.status_code == 200, book.text
    assert book.json()["completion"]["ready"] is True
    plan = client.post(f'/api/v1/writing/projects/{data["project"]}/book-plan', headers=headers,
                       json={"end_condition": "终章完成渡口旧案", "required_end_phrases": [],
                             "forbidden_end_phrases": ["第4章正文"]})
    assert plan.status_code == 201, plan.text
    assert plan.json()["version_no"] == 1
    blocked_by_plan = client.patch(f'/api/v1/projects/{data["project"]}',
                                   json={"status": "completed"}, headers=headers)
    assert blocked_by_plan.status_code == 409 and "蓝图禁入短语" in blocked_by_plan.json()["detail"]
    plan2 = client.post(f'/api/v1/writing/projects/{data["project"]}/book-plan', headers=headers,
                        json={"end_condition": "终章完成渡口旧案", "required_end_phrases": ["第4章正文"],
                              "forbidden_end_phrases": ["五年之约", "新的远征"]})
    assert plan2.status_code == 201 and plan2.json()["version_no"] == 2
    latest = client.get(f'/api/v1/writing/projects/{data["project"]}/book-plan', headers=headers)
    assert latest.json()["version_no"] == 2
    book = client.get(path + "/book", headers=headers)
    assert book.json()["completion"]["ready"] is True and book.json()["completion"]["book_plan_version"] == 2
    health = client.get(f'/api/v1/writing/projects/{data["project"]}/health', headers=headers)
    assert health.status_code == 200, health.text
    assert health.json()["consistency"]["major_count"] == 0
    completed = client.patch(f'/api/v1/projects/{data["project"]}', json={"status": "completed"}, headers=headers)
    assert completed.status_code == 200, completed.text
    recheck = client.get(path + "/issues", headers=headers).json()
    assert recheck["total"] == 1 and recheck["items"][0]["status"] == "waived"


def test_global_repair_requires_explicit_confirmation(selection, monkeypatch):
    data = selection
    value = report(data).model_dump()
    value["issues"][0]["basis"] = {"kind": "world", "record_id": data["world"],
                                   "field": "rules", "quote": "施法消耗灵气"}
    monkeypatch.setattr(agents, "generate", lambda *args, **kwargs: ConsistencyReport.model_validate(value))
    path, _ = completed_report(data)
    client, headers = data["client"], data["headers"]["writer"]
    plan = client.post(path + "/repair/plan", headers=headers)
    assert plan.status_code == 200, plan.text
    assert plan.json()["scope"] == "global" and plan.json()["requires_confirmation"] is True
    blocked = client.post(path + "/repair/tasks", json={"suggestion": "改回世界规则"}, headers=headers)
    assert blocked.status_code == 409 and "confirm_global" in blocked.json()["detail"]
