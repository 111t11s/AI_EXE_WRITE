"""导入作品的功能边界：只允许拆解分析，其余生成/改写一律拒绝。

判定依据是 `novel_project.imported_from`（TXT 导入的原文件名）。查询带 5 秒缓存，
避免每个任务都打一次库；列还没迁移时放行（部署顺序上 SQL 先于重启）。
"""

import time

from fastapi import HTTPException
from sqlalchemy import text

CACHE_SECONDS = 5.0
# 以 (engine 标识, 项目 ID) 为键：测试里不同内存库会用同样的项目 ID。
_cache: dict[tuple[int, int], tuple[bool, float]] = {}

ALLOWED_JOB_KINDS = {"analysis"}


def is_imported(engine, project_id, connection=None) -> bool:
    """项目是否来自 TXT 导入。

    在已经打开事务的调用方（CRUD、保存正文）里必须把 connection 传进来：SQLite
    单连接池上再开一个连接会报「transaction within transaction」，被吞掉后就等于放行。
    """
    try:
        key = int(project_id)
    except (TypeError, ValueError):
        return False
    cache_key = (id(engine), key)
    cached = _cache.get(cache_key)
    now = time.monotonic()
    if cached and now - cached[1] < CACHE_SECONDS:
        return cached[0]
    sql = "SELECT imported_from FROM novel_project WHERE id = :id"
    try:
        if connection is not None:
            value = connection.execute(text(sql), {"id": key}).scalar()
        else:
            with engine.connect() as own:
                value = own.execute(text(sql), {"id": key}).scalar()
    except Exception:  # 未迁移/查询失败时不要卡住正常使用
        return False
    flag = bool(value)
    _cache[cache_key] = (flag, now)
    return flag


def remember(engine, project_id, imported: bool) -> None:
    """导入完成后立即写入缓存，避免第一次生成绕过检查。"""
    try:
        _cache[(id(engine), int(project_id))] = (bool(imported), time.monotonic())
    except (TypeError, ValueError):
        return


def ensure_writable(engine, project_id, action: str = "生成内容", connection=None) -> None:
    if project_id is not None and is_imported(engine, project_id, connection):
        raise HTTPException(
            409, f"导入的作品只支持「拆解分析」，不能{action}；如需续写或改写，请新建一本作品。")
