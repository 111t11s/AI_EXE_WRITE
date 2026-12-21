"""账号主模型：每个账号独立设置，未设置或不可用时回退系统默认模型。"""

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from api import account_api, generation_jobs
from api.database import get_database
from core import models
from core.models import ModelProfile
from db.accounts import account
from main import app
from test_writing_workflow import create_test_db


def fake_profiles():
    return (
        ModelProfile(id="deepseek_flash", label="DeepSeek Flash", model="deepseek-flash",
                     api_key="k", base_url="https://model.test/v1", timeout=30, main_model=True),
        ModelProfile(id="deepseek_pro", label="DeepSeek Pro", model="deepseek-v4-pro",
                     api_key="k", base_url="https://model.test/v1", timeout=30, main_model=False),
    )


@pytest.fixture
def model_profiles(monkeypatch):
    monkeypatch.setattr(models, "model_profiles", fake_profiles)


def test_resolve_profile_prefers_account_default_then_system_default(monkeypatch, model_profiles):
    assert models.resolve_profile(None).id == "deepseek_flash"
    assert models.resolve_profile("default").id == "deepseek_flash"
    assert models.resolve_profile("deepseek_pro").id == "deepseek_pro"

    token = models.ACCOUNT_DEFAULT_MODEL.set("deepseek_pro")
    try:
        assert models.resolve_profile(None).id == "deepseek_pro"
        assert models.resolve_profile("default").id == "deepseek_pro"
        # 请求显式指定的模型优先于账号主模型。
        assert models.resolve_profile("deepseek_flash").id == "deepseek_flash"
        # 账号主模型已不可用时回退系统默认，而不是报错。
        models.ACCOUNT_DEFAULT_MODEL.set("removed_model")
        assert models.resolve_profile(None).id == "deepseek_flash"
    finally:
        models.ACCOUNT_DEFAULT_MODEL.reset(token)
    assert models.resolve_profile(None).id == "deepseek_flash"


@pytest.fixture
def accounts(monkeypatch, model_profiles):
    engine = create_test_db()
    monkeypatch.setitem(app.dependency_overrides, get_database, lambda: engine)
    monkeypatch.setattr(generation_jobs, "store", generation_jobs.JobStore())
    with TestClient(app) as client:
        users = {}
        for name in ("alice", "bob"):
            response = client.post("/api/v1/auth/register",
                                   json={"username": name, "password": "test-password"})
            assert response.status_code == 201
            users[name] = response.json()
        yield engine, client, users
    engine.dispose()


def auth(user):
    return {"Authorization": "Bearer " + user["access_token"]}


def test_account_default_model_is_isolated_and_validated(accounts):
    engine, client, users = accounts
    alice, bob = users["alice"], users["bob"]

    initial = client.get("/api/v1/models", headers=auth(alice))
    assert initial.status_code == 200
    assert initial.json() == {
        "items": [
                {"id": "deepseek_flash", "label": "DeepSeek Flash", "model": "deepseek-flash", "thinking": False},
                {"id": "deepseek_pro", "label": "DeepSeek Pro", "model": "deepseek-v4-pro", "thinking": False},
        ],
        "default": "deepseek_flash",
        "system_default": "deepseek_flash",
        "account_default": None,
    }

    saved = client.put("/api/v1/models/default", headers=auth(alice), json={"model": "deepseek_pro"})
    assert saved.status_code == 200 and saved.headers["cache-control"] == "no-store"
    assert saved.json()["account_default"] == "deepseek_pro"
    assert saved.json()["default"] == "deepseek_pro"
    assert saved.json()["system_default"] == "deepseek_flash"
    assert client.get("/api/v1/auth/me", headers=auth(alice)).json()["default_model"] == "deepseek_pro"
    # 另一个账号仍跟随系统默认。
    other = client.get("/api/v1/models", headers=auth(bob)).json()
    assert other["account_default"] is None and other["default"] == "deepseek_flash"

    # 重新登录后设置仍然存在。
    login = client.post("/api/v1/auth/login", json={"username": "alice", "password": "test-password"})
    assert login.status_code == 200 and login.json()["account"]["default_model"] == "deepseek_pro"

    invalid = client.put("/api/v1/models/default", headers=auth(alice), json={"model": "unknown"})
    assert invalid.status_code == 422
    assert client.get("/api/v1/models", headers=auth(alice)).json()["account_default"] == "deepseek_pro"

    cleared = client.put("/api/v1/models/default", headers=auth(alice), json={"model": None})
    assert cleared.status_code == 200
    assert cleared.json()["account_default"] is None and cleared.json()["default"] == "deepseek_flash"


def test_get_current_account_sets_model_context_for_request(accounts):
    engine, _, users = accounts
    alice = users["alice"]
    client_token = alice["access_token"]
    with engine.begin() as connection:
        connection.execute(update(account).where(account.c.id == alice["account"]["id"])
                           .values(default_model="deepseek_pro"))

    async def run():
        iterator = account_api.get_current_account(client_token, engine)
        user = await iterator.__anext__()
        assert user.default_model == "deepseek_pro"
        assert models.ACCOUNT_DEFAULT_MODEL.get() == "deepseek_pro"
        try:
            with pytest.raises(StopAsyncIteration):
                await iterator.__anext__()
        finally:
            await iterator.aclose()
        assert models.ACCOUNT_DEFAULT_MODEL.get() is None

    asyncio.run(run())
