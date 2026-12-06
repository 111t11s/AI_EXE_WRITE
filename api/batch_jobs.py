"""多条目任务的统一分批入口。

约定：凡是「一次处理多章/多条」的任务，父任务只负责编排，每一项起一个子任务：
- 任务中心每条一行，能单独看进度；
- 父任务页显示逐条状态（`GET /generation-jobs/{id}/children`）；
- 单条失败只影响该条，父任务继续；
- 子任务不占每账号 3 个并发名额（`JobStore.start` 对带 `parent_job_id` 的跳过上限）。
"""

from uuid import uuid4

from api import generation_jobs


def start_child(*, account_id: int, kind: str, title: str, project_id=None, resource_id=None,
                extra: dict | None = None, operation):
    """在父任务上下文里起一个子任务；返回 job（用 store.wait 等它结束）。"""
    request = {"parent_job_id": generation_jobs.current_job_id()}
    if extra:
        request.update(extra)
    return generation_jobs.store.start(
        account_id=account_id, key=f"{kind}:{uuid4().hex}", kind=kind, title=title,
        project_id=project_id, resource_id=resource_id, request=request, operation=operation)


async def run_child(**kwargs):
    """起子任务并等它结束；失败时抛 HTTPException（调用方决定是否跳过）。"""
    job = start_child(**kwargs)
    return await generation_jobs.store.wait(job)
