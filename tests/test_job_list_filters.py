"""任务中心列表：子任务不单独出现，父任务带 child_count；支持按日期窗口筛选。"""

from datetime import datetime, timedelta, timezone

from api import generation_jobs
from api.generation_jobs import GenerationJob


def make_job(store, job_id, *, kind="draft", title="任务", request=None, created_at=None,
             account_id=1, project_id=None):
    job = GenerationJob(id=job_id, account_id=account_id, key=job_id, kind=kind, title=title,
                        project_id=project_id, resource_id=None, request=request)
    job.status = "completed"
    job.created_at = created_at or datetime.now(timezone.utc)
    store.jobs[job_id] = job
    return job


def test_children_are_hidden_and_counted_on_parent():
    store = generation_jobs.JobStore()
    make_job(store, "parent", kind="plan", title="生成章节规划")
    make_job(store, "child-1", kind="plan_chapter", title="章节规划 · 第 1 章",
             request={"parent_job_id": "parent", "chapter_number": 1})
    make_job(store, "child-2", kind="plan_chapter", title="章节规划 · 第 2 章",
             request={"parent_job_id": "parent", "chapter_number": 2})
    make_job(store, "other", kind="draft", title="正文")

    page = store.page(1, category="all")
    ids = [row["id"] for row in page["items"]]
    assert "parent" in ids and "other" in ids
    assert "child-1" not in ids and "child-2" not in ids
    parent = next(row for row in page["items"] if row["id"] == "parent")
    assert parent["child_count"] == 2
    assert page["total"] == 2


def test_date_window_filters_jobs():
    store = generation_jobs.JobStore()
    now = datetime.now(timezone.utc)
    make_job(store, "today", title="今天", created_at=now)
    make_job(store, "yesterday", title="昨天", created_at=now - timedelta(days=2))

    start = (now - timedelta(hours=1)).replace(tzinfo=None)
    end = (now + timedelta(hours=1)).replace(tzinfo=None)
    page = store.page(1, category="all", since=start, until=end)
    ids = [row["id"] for row in page["items"]]
    assert ids == ["today"]
    assert page["total"] == 1

    everything = store.page(1, category="all")
    assert everything["total"] == 2


def test_counts_respect_date_window():
    store = generation_jobs.JobStore()
    now = datetime.now(timezone.utc)
    make_job(store, "a", kind="draft", created_at=now)
    make_job(store, "b", kind="outline", created_at=now - timedelta(days=3))

    start = (now - timedelta(hours=1)).replace(tzinfo=None)
    end = (now + timedelta(hours=1)).replace(tzinfo=None)
    page = store.page(1, category="all", since=start, until=end)
    assert page["counts"]["category"]["all"] == 1
    assert page["counts"]["status"]["all"] == 1


def test_category_and_status_accept_multiple_values():
    store = generation_jobs.JobStore()
    now = datetime.now(timezone.utc)
    make_job(store, "draft-ok", kind="draft", created_at=now)
    make_job(store, "outline-ok", kind="outline", created_at=now)
    make_job(store, "role-ok", kind="characters", created_at=now)
    failed = make_job(store, "outline-failed", kind="outline", created_at=now)
    failed.status = "failed"

    page = store.page(1, category="draft,outline")
    assert {row["id"] for row in page["items"]} == {"draft-ok", "outline-ok", "outline-failed"}
    assert page["total"] == 3

    page = store.page(1, category="draft,outline", status="failed")
    assert [row["id"] for row in page["items"]] == ["outline-failed"]
    assert page["total"] == 1

    page = store.page(1, category="all", status="completed,failed")
    assert {row["id"] for row in page["items"]} == {"draft-ok", "outline-ok", "role-ok", "outline-failed"}

    # "all" 与空值仍然表示不过滤。
    assert store.page(1, category="all", status="all")["total"] == 4
    assert store.page(1, category="", status="")["total"] == 4
