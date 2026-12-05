"""账号创作偏好：规范化、历史归纳、读写接口。"""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api import generation_jobs
from api.account_preferences import derive, merged, normalize, save
from api.database import get_database
from main import app

from test_writing_workflow import create_test_db

PROJECT = dict(title="偏好测试", genre="都市", setting="现代都市", tone="轻松", target_length="长篇",
               protagonist_goal="查清旧案")


@pytest.fixture
def accounts(monkeypatch):
    engine = create_test_db()
    monkeypatch.setitem(app.dependency_overrides, get_database, lambda: engine)
    monkeypatch.setattr(generation_jobs, "store", generation_jobs.JobStore())
    with TestClient(app) as client:
        def register(username):
            response = client.post("/api/v1/auth/register",
                                   json={"username": username, "password": "test-password"})
            assert response.status_code == 201, response.text
            return {"Authorization": f"Bearer {response.json()['access_token']}"}

        writer = register("writer")
        other = register("other")
        yield SimpleNamespace(engine=engine, client=client, headers=writer, other=other)


def test_normalize_keeps_known_keys_and_limits():
    clean = normalize({"genres": ["都市", "都市", " 玄幻 ", ""], "tones": "轻松",
                       "unknown": ["x"], "typical_chapters": 30})
    assert clean["genres"] == ["都市", "玄幻"]
    assert clean["tones"] == ["轻松"]
    assert clean["typical_chapters"] == 30
    assert "unknown" not in clean
    assert normalize(None) == {"genres": [], "styles": [], "tones": [], "lengths": [], "dislikes": []}
    assert normalize({"typical_chapters": 9999}) == {"genres": [], "styles": [], "tones": [],
                                                    "lengths": [], "dislikes": []}


def test_derive_learns_from_projects(accounts):
    for title in ("甲", "乙"):
        response = accounts.client.post("/api/v1/projects", json={**PROJECT, "title": title},
                                        headers=accounts.headers)
        assert response.status_code == 201, response.text
    learned = derive(accounts.engine, 1)
    assert learned["genres"] == ["都市"]
    assert learned["tones"] == ["轻松"]
    assert learned["lengths"] == ["长篇"]
    # 另一个账号没有作品、没有偏好
    assert derive(accounts.engine, 2)["genres"] == []


def test_preferences_api_roundtrip_and_isolation(accounts):
    initial = accounts.client.get("/api/v1/auth/preferences", headers=accounts.headers)
    assert initial.status_code == 200
    assert initial.json()["preferences"]["genres"] == []

    saved = accounts.client.patch("/api/v1/auth/preferences", json={
        "genres": ["民国"], "styles": ["冷静克制"], "dislikes": ["穿越"], "typical_chapters": 40},
        headers=accounts.headers)
    assert saved.status_code == 200, saved.text
    assert saved.json()["preferences"]["genres"] == ["民国"]
    assert saved.json()["stored"]["styles"] == ["冷静克制"]

    # 手动项与历史归纳合并，手动项在前
    accounts.client.post("/api/v1/projects", json=PROJECT, headers=accounts.headers)
    merged_prefs = accounts.client.get("/api/v1/auth/preferences", headers=accounts.headers).json()["preferences"]
    assert merged_prefs["genres"] == ["民国", "都市"]
    assert merged_prefs["typical_chapters"] == 40

    # 账号之间互不影响
    other = accounts.client.get("/api/v1/auth/preferences", headers=accounts.other).json()["preferences"]
    assert other["genres"] == []


def test_save_then_merge_uses_manual_first(accounts):
    save(accounts.engine, 1, {"genres": ["科幻"]})
    result = merged(accounts.engine, 1)
    assert result["genres"][0] == "科幻"
