"""多条目任务的统一分批入口。

约定：凡是「一次处理多章/多条」的任务，父任务只负责编排，每一项起一个子任务：
- 任务中心每条一行，能单独看进度；
- 父任务页显示逐条状态（`GET /generation-jobs/{id}/children`）；
- 单条失败只影响该条，父任务继续；
- 子任务不占每账号 3 个并发名额（`JobStore.start` 对带 `parent_job_id` 的跳过上限）；
- 子任务失败会自动重试，最多尝试 3 次，第 3 次仍失败才判定该子任务失败。
"""

import asyncio
from uuid import uuid4

from fastapi import HTTPException

from agents.llm_streaming import emit_generation_event
from api import generation_jobs

MAX_CHILD_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 0.5


def _retryable(exc: Exception) -> bool:
    if isinstance(exc, HTTPException):
        return exc.status_code in (408, 409, 425, 429) or exc.status_code >= 500
    return True


def retry_operation(operation):
    """给后台任务操作加上最多 3 次尝试（失败自动重试）的包装。"""
    async def runner():
        last_error = None
        for attempt in range(1, MAX_CHILD_ATTEMPTS + 1):
            try:
                return await operation()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                last_error = exc
                if attempt >= MAX_CHILD_ATTEMPTS or not _retryable(exc):
                    raise
                reason = exc.detail if isinstance(exc, HTTPException) else "生成过程异常"
                emit_generation_event(
                    "status",
                    message=f"第 {attempt}/{MAX_CHILD_ATTEMPTS} 次失败：{str(reason)[:120]}；正在自动重试…")
                await asyncio.sleep(RETRY_DELAY_SECONDS * attempt)
        raise last_error

    return runner


def start_child(*, account_id: int, kind: str, title: str, project_id=None, resource_id=None,
                extra: dict | None = None, operation):
    """在父任务上下文里起一个子任务；返回 job（用 store.wait 等它结束）。"""
    request = {"parent_job_id": generation_jobs.current_job_id()}
    if extra:
        request.update(extra)
    return generation_jobs.store.start(
        account_id=account_id, key=f"{kind}:{uuid4().hex}", kind=kind, title=title,
        project_id=project_id, resource_id=resource_id, request=request,
        operation=retry_operation(operation))


async def run_child(**kwargs):
    """起子任务并等它结束；失败时抛 HTTPException（调用方决定是否跳过）。"""
    job = start_child(**kwargs)
    return await generation_jobs.store.wait(job)
