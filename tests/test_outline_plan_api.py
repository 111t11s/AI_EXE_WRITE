"""大纲规划端点的 HTTP 冒烟：台账、方向、需求、骨架、简报与统计。"""

from agents import writing_agents as agents
from api.writing_schemas import (CastRequirements, CastSlot, DirectionCandidate, DirectionCandidates,
                                 FactionNeed, SkeletonDraft, SkeletonStage)
from test_character_generation import novel  # noqa: F401 - pytest fixture


def test_outline_plan_endpoints(novel, monkeypatch):
    headers = novel["headers"]["writer"]
    client = novel["client"]
    project = novel["project"]
    direction = DirectionCandidate(id="A", function="兑现", headline="验证灵脉",
                                   main_conflict="宗门阻止", key_events=["当众施术"],
                                   ending_hook="更高层")

    def fake_generate(role, context, profile=None):
        if role is agents.OUTLINE_DIRECTOR:
            return DirectionCandidates(digest="测试", candidates=[direction])
        if role is agents.OUTLINE_DIRECTION_ADOPT:
            return direction
        if role is agents.OUTLINE_REQUIREMENTS:
            return CastRequirements(characters=[CastSlot(slot="反派", count=1, function="压制验证")],
                                    factions=[FactionNeed(mode="reuse", name="渡舟盟")])
        if role is agents.OUTLINE_SKELETON:
            return SkeletonDraft(function="兑现", theme="验证灵脉", stages=[
                SkeletonStage(index=1, goal="试探", obstacle="宗门", result="成功"),
                SkeletonStage(index=2, goal="对抗", obstacle="封锁", result="失败")])
        raise AssertionError(f"未预期的角色：{role.title}")

    monkeypatch.setattr(agents, "generate", fake_generate)
    base = f"/api/v1/writing/projects/{project}/outline-plan"

    ledger = client.get(f"{base}/ledger", params={"volume_number": 2}, headers=headers)
    assert ledger.status_code == 200, ledger.text
    assert ledger.json()["ledger"]["previous_volume"]["title"] == "寻脉卷"

    directions = client.post(f"{base}/directions", json={"volume_number": 2}, headers=headers)
    assert directions.status_code == 200, directions.text
    candidate = directions.json()["candidates"][0]
    assert candidate["id"] == "A" and candidate["headline"] == "验证灵脉"

    adopted = client.post(f"{base}/directions/adopt", headers=headers,
                          json={"volume_number": 2, "custom_text": "我想让主角输一次"})
    assert adopted.status_code == 200, adopted.text
    assert adopted.json()["direction"]["headline"] == "验证灵脉"

    skeleton_payload = {"function": "兑现", "theme": "验证灵脉", "stages": [
        {"index": 1, "goal": "试探", "obstacle": "宗门", "result": "成功"}]}
    requirements = client.post(f"{base}/requirements", headers=headers, json={
        "volume_number": 2, "direction": candidate, "skeleton": skeleton_payload})
    assert requirements.status_code == 200, requirements.text
    requirement_data = requirements.json()["requirements"]
    assert requirement_data["characters"][0]["slot"] == "反派"
    assert requirement_data["factions"][0]["mode"] == "reuse"

    skeleton = client.post(f"{base}/skeleton", headers=headers,
                           json={"volume_number": 2, "direction": candidate})
    assert skeleton.status_code == 200, skeleton.text
    skeleton_data = skeleton.json()["skeleton"]
    assert [stage["index"] for stage in skeleton_data["stages"]] == [1, 2]

    brief = client.post(f"{base}/brief", headers=headers, json={
        "volume_number": 2, "direction": candidate, "skeleton": skeleton_data,
        "requirements": requirement_data, "must_events": ["当众施术"],
        "plant": [{"title": "旧票日期", "summary": "指向事故"}]})
    assert brief.status_code == 200, brief.text
    brief_data = brief.json()["brief"]
    assert brief_data["cast_requirements"][0]["slot"] == "反派"
    assert brief_data["foreshadow_intent"]["plant"][0]["title"] == "旧票日期"
    assert brief_data["stages"][0]["goal"] == "试探"

    metrics = client.get(f"{base}/metrics", headers=headers)
    assert metrics.status_code == 200, metrics.text
    assert metrics.json()["metrics"]["supported"] is True

    unbound = client.get(f"{base}/cast/unbound", headers=headers)
    assert unbound.status_code == 200 and isinstance(unbound.json()["characters"], list)
    cleanup = client.post(f"{base}/cast/cleanup", headers=headers)
    assert cleanup.status_code == 200 and isinstance(cleanup.json()["deleted"], list)


def test_outline_plan_endpoints_require_owner(novel):
    headers = novel["headers"]["other"]
    project = novel["project"]
    base = f"/api/v1/writing/projects/{project}/outline-plan"
    assert client_get_status(novel, f"{base}/ledger", headers) == 404
    assert client_get_status(novel, f"{base}/metrics", headers) == 404


def test_plan_draft_roundtrip(novel):
    headers = novel["headers"]["writer"]
    client = novel["client"]
    project = novel["project"]
    base = f"/api/v1/writing/projects/{project}/outline-plan"
    payload = {"volume_number": 2, "stage": "skeleton",
               "state": {"volumeNumber": 2, "min": 12000, "skeleton": {"theme": "验证"}}}
    saved = client.put(f"{base}/draft", json=payload, headers=headers)
    assert saved.status_code == 200 and saved.json()["saved"] is True
    loaded = client.get(f"{base}/draft", params={"volume_number": 2}, headers=headers)
    assert loaded.json()["draft"]["stage"] == "skeleton"
    assert loaded.json()["draft"]["state"]["skeleton"]["theme"] == "验证"
    removed = client.delete(f"{base}/draft", params={"volume_number": 2}, headers=headers)
    assert removed.status_code == 200 and removed.json()["removed"] is True
    assert client.get(f"{base}/draft", params={"volume_number": 2}, headers=headers).json()["draft"] is None


def test_plan_directions_task_runs_in_background(novel, monkeypatch):
    import time

    headers = novel["headers"]["writer"]
    client = novel["client"]
    project = novel["project"]
    direction = DirectionCandidate(id="A", function="兑现", headline="验证灵脉",
                                   main_conflict="宗门阻止", key_events=["当众施术"])

    def fake_generate(role, context, profile=None):
        if role is agents.OUTLINE_DIRECTOR:
            return DirectionCandidates(digest="任务测试", candidates=[direction])
        raise AssertionError(f"未预期的角色：{role.title}")

    monkeypatch.setattr(agents, "generate", fake_generate)
    response = client.post(f"/api/v1/writing/projects/{project}/outline-plan/directions/tasks",
                           json={"volume_number": 2}, headers=headers)
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    detail = None
    for _ in range(80):
        detail = client.get(f"/api/v1/generation-jobs/{job_id}", headers=headers).json()
        if detail["status"] in {"completed", "failed"}:
            break
        time.sleep(0.05)
    assert detail and detail["status"] == "completed", detail
    assert detail["kind"] == "outline_directions"
    assert detail["result"]["candidates"][0]["id"] == "A"
    assert detail["request"]["volume_number"] == 2


def test_plan_brief_task_keeps_must_cast(novel):
    import time

    headers = novel["headers"]["writer"]
    client = novel["client"]
    project = novel["project"]
    base = f"/api/v1/writing/projects/{project}/outline-plan"
    payload = {
        "volume_number": 2,
        "direction": {"id": "A", "function": "兑现", "headline": "验证灵脉", "main_conflict": "宗门阻止"},
        "skeleton": {"function": "兑现", "theme": "验证灵脉", "stages": [
            {"index": 1, "goal": "试探", "obstacle": "宗门", "result": "成功"}]},
        "requirements": {"characters": [
            {"slot": "反派", "count": 1, "function": "压制验证", "stages": [1]}], "factions": []},
        "must_cast": [{"character_id": 9, "name": "沈青", "role": "反派", "stages": [1]}],
        "target_word_min": 12000, "target_word_max": 16000,
    }
    response = client.post(f"{base}/brief/tasks", json=payload, headers=headers)
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    detail = None
    for _ in range(80):
        detail = client.get(f"/api/v1/generation-jobs/{job_id}", headers=headers).json()
        if detail["status"] in {"completed", "failed"}:
            break
        time.sleep(0.05)
    assert detail and detail["status"] == "completed", detail
    assert detail["result"]["brief"]["must_cast"][0]["name"] == "沈青"
    assert detail["result"]["plan"]["stage"] == "brief"


def test_cancel_plan_task(novel, monkeypatch):
    import asyncio
    import time

    headers = novel["headers"]["writer"]
    client = novel["client"]
    project = novel["project"]

    async def slow_generate(role, context, profile=None):
        await asyncio.sleep(10)

    monkeypatch.setattr(agents, "generate", slow_generate)
    response = client.post(f"/api/v1/writing/projects/{project}/outline-plan/directions/tasks",
                           json={"volume_number": 2}, headers=headers)
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    cancelled = client.post(f"/api/v1/generation-jobs/{job_id}/cancel", headers=headers)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["cancelled"] is True
    detail = None
    for _ in range(80):
        detail = client.get(f"/api/v1/generation-jobs/{job_id}", headers=headers).json()
        if detail["status"] in {"completed", "failed"}:
            break
        time.sleep(0.05)
    assert detail and detail["status"] == "failed", detail
    assert detail["message"] == "任务已终止"
    again = client.post(f"/api/v1/generation-jobs/{job_id}/cancel", headers=headers)
    assert again.status_code == 200 and again.json()["cancelled"] is False


def client_get_status(novel, url, headers):
    return novel["client"].get(url, headers=headers).status_code
