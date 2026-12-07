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


def client_get_status(novel, url, headers):
    return novel["client"].get(url, headers=headers).status_code
