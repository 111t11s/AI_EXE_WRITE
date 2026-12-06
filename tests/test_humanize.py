"""减弱 AI 痕迹：改写正文、保留事实，并把前后痕迹数量回执给用户。"""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from api import generation_jobs
from api import import_guard
from api import novel_writing_api as writing
from api.database import get_database
from api.novel_tables import tables
from api.writing_schemas import HumanizeChange, HumanizeDraft
from main import app

from test_writing_workflow import create_test_db

PROJECT = dict(title="去味测试", genre="都市", setting="现代都市", tone="轻松", target_length="长篇",
               protagonist_goal="查清旧案")
AI_ISH = ("他缓缓走进院子。不是害怕，而是不甘。\n\n眼中闪过一丝慌乱，嘴角勾起一抹笑意。\n\n"
          "仿佛一切都慢了下来。\n\n这一刻，他明白了。\n\n总之，事情不会就这样结束。\n")
CLEAN = ("雨停时，院墙上的水还在往下滴。\n\n"
         "他把伞靠在门边，脱下湿透的外套，顺手搭在椅背上。\n\n"
         "灶台还温着，锅里留着半碗粥。他端起来，坐在门槛上喝完，把碗放回灶沿。\n\n"
         "阿婆在里屋问了一句，他应了声，没说自己刚从哪儿回来。\n\n"
         "院外有人挑着担子走过，竹扁担吱呀作响，声音渐渐远了。\n\n"
         "屋檐下的水珠一颗颗砸在石阶上，溅起细小的水花。\n\n"
         "「回来了？」阿婆隔着门问。\n\n"
         "「嗯。」他把湿鞋踢到门槛外。\n\n"
         "「灶上有粥，自己盛。」\n\n"
         "「知道了。」他没抬头。\n\n"
         "「明天还去码头？」阿婆又问。\n\n"
         "「去。」他答得很快。\n\n"
         "他把碗放回灶沿，走到院中，抬头看了一会儿天。\n\n"
         "云散了，月亮出来，照在湿漉漉的石板上。\n\n"
         "他站着没动，直到屋里传来阿婆的咳嗽声，才转身回屋，把门闩好。\n\n"
         "屋里没点灯，他摸黑躺下，把那只旧木盒放在枕边。\n\n"
         "他把木盒往里推了推，合上眼。\n")


@pytest.fixture
def novel(monkeypatch):
    import_guard._cache.clear()
    engine = create_test_db()
    monkeypatch.setitem(app.dependency_overrides, get_database, lambda: engine)
    monkeypatch.setattr(generation_jobs, "store", generation_jobs.JobStore())
    with TestClient(app) as client:
        token = client.post("/api/v1/auth/register",
                            json={"username": "writer1", "password": "test-password"}).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        def create(path, **body):
            response = client.post(f"/api/v1/{path}", json=body, headers=headers)
            assert response.status_code == 201, response.text
            return response.json()["id"]

        project = create("projects", **PROJECT)
        outline = create("outlines", project_id=project, version_no=1, summary="一版", central_conflict="冲突")
        volume = create("outline-volumes", outline_id=outline, volume_number=1, title="第一卷", summary="卷摘要")
        chapter = create("chapters", project_id=project, volume_id=volume, chapter_number=1, title="第 1 章",
                         summary="计划", content=AI_ISH, status="draft", word_count=120)
        second = create("chapters", project_id=project, volume_id=volume, chapter_number=2, title="第 2 章",
                        summary="计划", content=CLEAN, status="draft", word_count=120)
        account_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
        yield SimpleNamespace(engine=engine, client=client, headers=headers, project=project,
                              outline=outline, volume=volume, chapter=chapter, second=second,
                              account_id=account_id)


def patch_generation(monkeypatch, novel, artifact):
    async def loader(_loader, chapter_id, *_rest):
        row = chapter_row(novel) if chapter_id == novel.chapter else _second_row(novel)
        return {"project": {"id": novel.project}, "world": {"id": 1, "summary": "", "rules": ""},
                "characters": [], "previous_chapter": None, "chapter": dict(row),
                "selected_chapters": [dict(row)], "volumes": [], "foreshadows": []}

    async def attach(_engine, _chapter_id, context):
        return context

    async def attach_facts(_engine, context):
        return context

    async def fake_generate(role, context, payload):
        return artifact

    monkeypatch.setattr(writing, "load_context", loader)
    monkeypatch.setattr(writing, "attach_chapter_characters", attach)
    monkeypatch.setattr(writing, "attach_project_facts", attach_facts)
    monkeypatch.setattr(writing, "generate", fake_generate)


def chapter_row(novel):
    with novel.engine.connect() as connection:
        return connection.execute(select(tables["novel_chapter"]).where(
            tables["novel_chapter"].c.id == novel.chapter)).mappings().one()


def test_humanize_rewrites_and_reports_counts(novel, monkeypatch):
    artifact = HumanizeDraft(content=CLEAN * 8,
                             changes=[HumanizeChange(kind="对比句", before="不是害怕，而是不甘",
                                                     after="他不甘", reason="删掉否认前半句")],
                             summary="去掉对比句和收尾短段")
    patch_generation(monkeypatch, novel, artifact)
    user = SimpleNamespace(id=novel.account_id)
    payload = writing.HumanizeRequest(strength="standard")
    receipt = asyncio.run(writing.humanize_chapter_text(novel.chapter, payload, user, novel.engine))
    assert receipt["tells_before"]["total"] > receipt["tells_after"]["total"]
    assert receipt["changes"][0]["kind"] == "对比句"
    assert "AI 痕迹从" in receipt["warning"]
    assert chapter_row(novel)["content"].startswith("雨停时")


def test_humanize_can_be_previewed_without_model(novel):
    response = novel.client.get(f"/api/v1/writing/chapters/{novel.chapter}/ai-tells", headers=novel.headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] > 0 and body["findings"]
    assert "减弱 AI 痕迹" in response.json()["suggestion"] or body["suggestion"]


def test_humanize_blocked_for_imported_books(novel, monkeypatch):
    marked = novel.client.patch(f"/api/v1/projects/{novel.project}", json={"imported_from": "牧神记.txt"},
                                headers=novel.headers)
    assert marked.status_code == 200, marked.text
    import_guard._cache.clear()
    artifact = HumanizeDraft(content=CLEAN * 8)
    patch_generation(monkeypatch, novel, artifact)
    user = SimpleNamespace(id=novel.account_id)
    with pytest.raises(HTTPException) as error:
        asyncio.run(writing.humanize_chapter_text(novel.chapter, writing.HumanizeRequest(), user, novel.engine))
    assert error.value.status_code == 409
    assert "拆解" in error.value.detail


def test_project_ai_tells_scans_all_chapters(novel):
    response = novel.client.get(f"/api/v1/writing/projects/{novel.project}/ai-tells", headers=novel.headers)
    assert response.status_code == 200, response.text
    body = response.json()
    rows = body["chapters"]
    assert len(rows) == 2
    assert all(row.get("chapter_id") for row in rows)
    assert rows[0]["per_1000"] >= rows[1]["per_1000"]
    assert body["high_count"] >= 1
    assert rows[0]["labels"]


def test_batch_humanize_rewrites_each_chapter(novel, monkeypatch):
    patch_generation(monkeypatch, novel, HumanizeDraft(content=CLEAN * 8, summary="去味"))
    user = SimpleNamespace(id=novel.account_id)
    payload = writing.BatchHumanizeRequest(chapter_ids=[novel.chapter, novel.second])
    receipt = asyncio.run(writing.batch_humanize(novel.project, payload, user, novel.engine))
    assert receipt["fixed_count"] == 2 and receipt["failed_count"] == 0
    assert all(row["total_after"] <= row["total_before"] for row in receipt["chapters"]), receipt["chapters"]
    children = [job for job in generation_jobs.store.jobs.values() if job.kind == "humanize"]
    assert len(children) == 2, [job.title for job in children]
    assert all(job.status == "completed" for job in children)
    assert all("parent_job_id" in job.request for job in children)


def test_batch_humanize_keeps_going_after_one_failure(novel, monkeypatch):
    async def loader(_loader, chapter_id, *_rest):
        row = chapter_row(novel) if chapter_id == novel.chapter else _second_row(novel)
        return {"project": {"id": novel.project}, "world": {"id": 1, "summary": "", "rules": ""},
                "characters": [], "previous_chapter": None, "chapter": dict(row),
                "selected_chapters": [dict(row)], "volumes": [], "foreshadows": []}

    async def attach(_engine, _chapter_id, context):
        return context

    async def attach_facts(_engine, context):
        return context

    async def fake_generate(role, context, payload):
        if context["chapter"]["chapter_number"] == 1:
            raise RuntimeError("模型挂了")
        return HumanizeDraft(content=CLEAN * 8, summary="去味")

    monkeypatch.setattr(writing, "load_context", loader)
    monkeypatch.setattr(writing, "attach_chapter_characters", attach)
    monkeypatch.setattr(writing, "attach_project_facts", attach_facts)
    monkeypatch.setattr(writing, "generate", fake_generate)
    user = SimpleNamespace(id=novel.account_id)
    payload = writing.BatchHumanizeRequest(chapter_ids=[novel.chapter, novel.second])
    receipt = asyncio.run(writing.batch_humanize(novel.project, payload, user, novel.engine))
    assert receipt["fixed_count"] == 1 and receipt["failed_count"] == 1
    assert receipt["warnings"]

def _second_row(novel):
    with novel.engine.connect() as connection:
        return connection.execute(select(tables["novel_chapter"]).where(
            tables["novel_chapter"].c.id == novel.second)).mappings().one()
