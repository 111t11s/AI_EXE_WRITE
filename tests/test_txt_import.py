"""TXT 导入：解析书籍详情与章节，并建成可继续创作的项目。"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api import generation_jobs
from api.database import get_database
from api.novel_tables import tables
from api.txt_import import chinese_number, decode_text, parse_novel, summarize, text_length
from main import app

from test_writing_workflow import create_test_db

SAMPLE = Path("meterials") / "小说工作台" / "牧神记 作者：宅猪(1).txt"
SMALL = """测试书名
作者: 某甲
简介:
周点击：1
总收藏：2
👻  简介：
　　一句话简介：天黑别出门。
　　第二段简介。

第一章 开端
　　第一段正文。
　　“对话。”

第二章 转折
　　第二段正文。

第三章 收尾
　　结尾正文。
"""


@pytest.fixture
def client_account(monkeypatch):
    engine = create_test_db()
    monkeypatch.setitem(app.dependency_overrides, get_database, lambda: engine)
    monkeypatch.setattr(generation_jobs, "store", generation_jobs.JobStore())
    with TestClient(app) as client:
        token = client.post("/api/v1/auth/register",
                            json={"username": "writer", "password": "test-password"}).json()["access_token"]
        yield SimpleNamespace(engine=engine, client=client, headers={"Authorization": f"Bearer {token}"})


from types import SimpleNamespace  # noqa: E402  (fixture 里用到，放在导入区下方便于阅读)


def test_chinese_numbers():
    assert chinese_number("十二") == 12
    assert chinese_number("二十三") == 23
    assert chinese_number("一百零五") == 105
    assert chinese_number("一千二百三十四") == 1234
    assert chinese_number("１２") == 12
    assert chinese_number("第") is None


def test_parse_book_details_and_chapters():
    parsed = parse_novel(SMALL, "测试书名.txt")
    assert parsed["title"] == "测试书名"
    assert parsed["author"] == "某甲"
    assert "天黑别出门" in parsed["intro"] and "周点击" not in parsed["intro"]
    assert parsed["chapter_count"] == 3
    assert [row["chapter_number"] for row in parsed["volumes"][0]["chapters"]] == [1, 2, 3]
    first = parsed["volumes"][0]["chapters"][0]
    assert first["content"].startswith("第一段正文。")
    assert first["chars"] == text_length(first["content"])


def test_parse_real_novel_file():
    raw = SAMPLE.read_bytes()
    text, encoding = decode_text(raw)
    assert encoding in {"utf-8-sig", "utf-8"}
    parsed = parse_novel(text, SAMPLE.name)
    assert parsed["title"] == "牧神记"
    assert parsed["author"] == "宅猪"
    assert "大墟的祖训" in parsed["intro"] and "书友群" not in parsed["intro"]
    assert parsed["chapter_count"] == 9
    assert any("缺 1 章" in warning and "5" in warning for warning in parsed["warnings"])
    assert parsed["total_chars"] > 20000
    numbers = [row["chapter_number"] for row in parsed["volumes"][0]["chapters"]]
    assert numbers == [1, 2, 3, 4, 6, 7, 8, 9, 10]


def test_gbk_file_is_decoded():
    text, encoding = decode_text(SMALL.encode("gb18030"))
    assert encoding == "gb18030"
    assert parse_novel(text, "测试书名.txt")["chapter_count"] == 3


def test_volume_headings_split_volumes():
    text = """书名
第一卷 风起
第一章 一
　　正文一。
第二章 二
　　正文二。
第二卷 云涌
第三章 三
　　正文三。
"""
    parsed = parse_novel(text, "书名.txt")
    assert [volume["title"] for volume in parsed["volumes"]] == ["风起", "云涌"]
    assert [len(volume["chapters"]) for volume in parsed["volumes"]] == [2, 1]
    assert parsed["volumes"][1]["chapters"][0]["chapter_number"] == 3


def test_preview_returns_no_content(client_account):
    response = client_account.client.post("/api/v1/writing/imports/preview",
                                          json={"filename": "测试书名.txt", "text": SMALL},
                                          headers=client_account.headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["title"] == "测试书名" and body["chapter_count"] == 3
    assert "content" not in body["volumes"][0]["chapters"][0]


def test_import_creates_project_with_chapters(client_account):
    response = client_account.client.post("/api/v1/writing/imports", json={
        "filename": "测试书名.txt", "text": SMALL, "title": "导入后的书名", "author": "某乙",
        "genre": "悬疑", "tone": "冷峻", "target_length": "短篇", "protagonist_goal": "查清真相",
    }, headers=client_account.headers)
    assert response.status_code == 201, response.text
    receipt = response.json()
    assert receipt["title"] == "导入后的书名" and receipt["author"] == "某乙"
    assert receipt["chapter_count"] == 3

    project = client_account.client.get(f"/api/v1/projects/{receipt['project_id']}",
                                        headers=client_account.headers)
    assert project.status_code == 200, project.text
    assert project.json()["author"] == "某乙"
    assert project.json()["imported_from"] == "测试书名.txt"
    # 导入时补一个占位世界观，否则续写/润色会被前端锁住。
    worlds = client_account.client.get("/api/v1/worlds", params={
        "project_id": receipt["project_id"]}, headers=client_account.headers)
    assert worlds.status_code == 200
    assert len(worlds.json()["items"]) == 1 and worlds.json()["items"][0]["is_current"] is True

    chapters = client_account.client.get("/api/v1/chapters", params={
        "project_id": receipt["project_id"], "limit": 20}, headers=client_account.headers)
    assert chapters.status_code == 200, chapters.text
    items = chapters.json()["items"]
    assert [row["chapter_number"] for row in items] == [1, 2, 3]
    assert all(row["status"] == "draft" and row["word_count"] > 0 for row in items)
    assert items[0]["content"].startswith("第一段正文。")

    volumes = client_account.client.get("/api/v1/outline-volumes", params={
        "outline_id": receipt["outline_id"]}, headers=client_account.headers)
    assert volumes.status_code == 200
    volume = volumes.json()["items"][0]
    assert (volume["planned_chapter_start"], volume["planned_chapter_end"]) == (1, 3)

    health = client_account.client.get(f"/api/v1/writing/projects/{receipt['project_id']}/health",
                                       headers=client_account.headers)
    assert health.status_code == 200, health.text
    assert health.json()["stats"]["written"] == 3


def test_import_rejects_text_without_chapters(client_account):
    response = client_account.client.post("/api/v1/writing/imports", json={
        "filename": "x.txt", "text": "只有一段没有章节的文本。"}, headers=client_account.headers)
    assert response.status_code == 422
    assert "第 X 章" in response.json()["detail"]


def test_zero_chapter_is_renumbered_instead_of_500(client_account):
    text = "书\n第0章 序\n序正文\n第1章 一\n正文一\n第2章 二\n正文二\n"
    response = client_account.client.post("/api/v1/writing/imports", json={
        "filename": "x.txt", "text": text}, headers=client_account.headers)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["chapter_count"] == 3
    assert any("重排" in warning for warning in body["warnings"])
    chapters = client_account.client.get("/api/v1/chapters", params={
        "project_id": body["project_id"], "limit": 20}, headers=client_account.headers).json()["items"]
    assert [row["chapter_number"] for row in chapters] == [1, 2, 3]


def test_duplicate_chapter_numbers_are_renumbered(client_account):
    text = "书\n第1章 一\n正文一\n第2章 二\n正文二\n第2章 重复\n正文重复\n第3章 三\n正文三\n"
    response = client_account.client.post("/api/v1/writing/imports", json={
        "filename": "x.txt", "text": text}, headers=client_account.headers)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["chapter_count"] == 4
    numbers = [row["chapter_number"] for row in client_account.client.get(
        "/api/v1/chapters", params={"project_id": body["project_id"], "limit": 20},
        headers=client_account.headers).json()["items"]]
    assert numbers == sorted(set(numbers)) and len(numbers) == 4


def test_control_characters_are_stripped(client_account):
    text = "书\n第1章 一\n正文一\x00带控制符\n第2章 二\n正文二\n"
    response = client_account.client.post("/api/v1/writing/imports", json={
        "filename": "x.txt", "text": text}, headers=client_account.headers)
    assert response.status_code == 201, response.text
    chapters = client_account.client.get("/api/v1/chapters", params={
        "project_id": response.json()["project_id"], "limit": 5}, headers=client_account.headers).json()["items"]
    assert "\x00" not in chapters[0]["content"]


def test_preview_warnings_are_capped():
    text = "书\n第1章 一\n正文一\n第900章 跳\n正文\n第901章 二\n正文二\n"
    parsed = parse_novel(text, "x.txt")
    summary = summarize(parsed)
    assert len(summary["warnings"]) <= 4
    assert all(len(warning) <= 160 for warning in summary["warnings"])