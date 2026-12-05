"""全书文风基准：注入 prompt、落库、第 1 章校准回填。"""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from agents import writing_agents as agents
from api import generation_jobs
from api import novel_writing_api as writing
from api.database import get_database
from api.novel_tables import tables
from api.writing_schemas import StyleBaselineDraft, StyleCalibrationDraft, WritingInput
from main import app

from test_writing_workflow import create_test_db

PROJECT = dict(title="文风测试", genre="都市", setting="现代都市", tone="冷静克制", target_length="长篇",
               protagonist_goal="查清旧案")
BASELINE = {"fingerprint": "短句为主，克制，少形容词；对话留潜台词。" * 3,
            "samples": ["他把旧票摊在灯下，日期已经看不清了。" * 20],
            "negative_list": ["情绪直接命名", "章末格言总结", "所有人同一种口语"],
            "calibration": []}


@pytest.fixture
def project(monkeypatch):
    engine = create_test_db()
    monkeypatch.setitem(app.dependency_overrides, get_database, lambda: engine)
    monkeypatch.setattr(generation_jobs, "store", generation_jobs.JobStore())
    with TestClient(app) as client:
        token = client.post("/api/v1/auth/register",
                            json={"username": "writer", "password": "test-password"}).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        created = client.post("/api/v1/projects", json=PROJECT, headers=headers)
        assert created.status_code == 201, created.text
        account_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
        yield SimpleNamespace(engine=engine, client=client, headers=headers, project=created.json()["id"],
                              account_id=account_id)


def project_row(engine, project_id):
    with engine.begin() as connection:
        return connection.execute(select(tables["novel_project"]).where(
            tables["novel_project"].c.id == project_id)).mappings().one()


def test_compact_baseline_limits_and_prompt_order():
    assert agents.compact_style_baseline(None) is None
    assert agents.compact_style_baseline({}) is None
    compact = agents.compact_style_baseline(BASELINE)
    assert compact["fingerprint"]
    assert len(compact["samples"]) == 1
    assert len(compact["samples"][0]) <= 900

    context = {"style_baseline": compact,
               "previous_chapter": {"chapter_number": 3, "ending": "他把信折好。"},
               "chapter": {"chapter_number": 4}}
    prompt, _ = agents.build_prompt(agents.DRAFT, context)
    baseline_at = prompt.index("【本书文风基准】")
    anchor_at = prompt.index("【语态锚】")
    assert baseline_at < anchor_at                  # 基准在语态锚之前，语态锚必须最后
    assert prompt.rstrip().endswith("他把信折好。")


def test_style_baseline_is_saved(project, monkeypatch):
    async def context(_session, _project_id):
        return {"project": {"id": project.project}}

    async def fake_generate(role, context, payload):
        assert role is agents.STYLE_BASELINE
        return StyleBaselineDraft(fingerprint=BASELINE["fingerprint"],
                                  opening_sample="他把旧票摊在灯下。" * 30,
                                  tension_sample="门外传来脚步声。" * 30,
                                  negative_list=BASELINE["negative_list"])

    monkeypatch.setattr(writing, "style_baseline_context", context)
    monkeypatch.setattr(writing, "novel_session", _dummy_session)
    monkeypatch.setattr(writing, "generate", fake_generate)
    user = SimpleNamespace(id=project.account_id)
    baseline = asyncio.run(writing.generate_style_baseline(
        project.project, WritingInput(), user, project.engine))
    assert baseline["fingerprint"] == BASELINE["fingerprint"]
    assert len(baseline["samples"]) == 2 and baseline["calibration"] == []
    stored = project_row(project.engine, project.project)["style_baseline"]
    assert stored["fingerprint"] == BASELINE["fingerprint"]


def test_calibration_is_backfilled_once(project, monkeypatch):
    from api import novel_writing_store as store
    store.save_style_baseline(project.engine, project.project, BASELINE)
    calls = []

    async def fake_generate(role, context, payload):
        calls.append(role)
        assert role is agents.STYLE_CALIBRATION
        return StyleCalibrationDraft(paragraphs=["他把旧票摊在灯下，日期看不清了。"])

    monkeypatch.setattr(writing, "novel_session", _dummy_session)
    monkeypatch.setattr(writing, "generate", fake_generate)
    monkeypatch.setattr(writing, "read", _read_project(project))
    user = SimpleNamespace(id=project.account_id)
    asyncio.run(writing.calibrate_style_baseline(project.project, "正文内容" * 10,
                                                 WritingInput(), user, project.engine))
    stored = project_row(project.engine, project.project)["style_baseline"]
    assert stored["calibration"] == ["他把旧票摊在灯下，日期看不清了。"]
    assert stored["fingerprint"] == BASELINE["fingerprint"]      # 原有内容保留

    asyncio.run(writing.calibrate_style_baseline(project.project, "正文内容" * 10,
                                                 WritingInput(), user, project.engine))
    assert len(calls) == 1                                        # 已有校准段落不再重复生成


class _DummySession:
    async def __aenter__(self):
        return None

    async def __aexit__(self, *args):
        return False


def _dummy_session():
    return _DummySession()


def _read_project(project):
    async def reader(_session, _table, record_id):
        # 和真实链路一样每次从库读，才能验证"已有校准段落就不再生成"
        return dict(project_row(project.engine, record_id))
    return reader
