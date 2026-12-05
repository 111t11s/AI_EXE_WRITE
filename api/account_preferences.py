"""账号级创作偏好：手动设置的偏好 + 从历史作品自动归纳的常用项。

只存"可复用的口味"，不存作品内容。自动归纳只看未删除项目的 genre/tone/target_length，
按出现次数排序；手动设置的项排在自动归纳之前并去重。
"""

from collections import Counter

from sqlalchemy import select, update

from api.database import transaction
from db.accounts import account

PREFERENCE_KEYS = ("genres", "styles", "tones", "lengths", "dislikes")
MAX_ITEMS = 12
MAX_LABEL = 60


def empty_preferences() -> dict:
    return {key: [] for key in PREFERENCE_KEYS}


def normalize(value) -> dict:
    """只保留已知键：字符串数组去重、去空、限量；非数组或超长值直接丢弃。"""
    result = empty_preferences()
    if not isinstance(value, dict):
        return result
    for key in PREFERENCE_KEYS:
        items = value.get(key)
        if items is None:
            continue
        if isinstance(items, str):
            items = [items]
        if not isinstance(items, (list, tuple)):
            continue
        seen = []
        for item in items:
            label = str(item or "").strip()[:MAX_LABEL]
            if label and label not in seen:
                seen.append(label)
        result[key] = seen[:MAX_ITEMS]
    chapters = value.get("typical_chapters")
    if isinstance(chapters, int) and 0 < chapters <= 500:
        result["typical_chapters"] = chapters
    return result


def load_stored(engine, account_id: int) -> dict:
    with transaction(engine) as connection:
        stored = connection.scalar(select(account.c.preferences).where(account.c.id == account_id))
    return normalize(stored)


def save(engine, account_id: int, preferences) -> dict:
    clean = normalize(preferences)
    with transaction(engine) as connection:
        connection.execute(update(account).where(account.c.id == account_id).values(preferences=clean))
    return clean


def derive(engine, account_id: int, limit: int = 4) -> dict:
    """从已有作品归纳常用题材/基调/篇幅；没有作品时返回空偏好。"""
    project = None
    from api.novel_tables import tables
    project = tables["novel_project"]
    with engine.connect() as connection:
        rows = connection.execute(select(project.c.genre, project.c.tone, project.c.target_length)
                                  .where(project.c.account_id == account_id,
                                         project.c.deleted_at.is_(None))).mappings().all()
    result = empty_preferences()
    if not rows:
        return result
    for key, column in (("genres", "genre"), ("tones", "tone"), ("lengths", "target_length")):
        counts = Counter(str(row[column] or "").strip() for row in rows if str(row[column] or "").strip())
        result[key] = [label for label, _ in counts.most_common(limit)]
    return result


def merged(engine, account_id: int) -> dict:
    """手动设置在先，自动归纳补位并去重。"""
    stored = load_stored(engine, account_id)
    derived = derive(engine, account_id)
    result = dict(stored)
    for key in ("genres", "tones", "lengths"):
        combined = list(stored.get(key) or [])
        for label in derived.get(key) or []:
            if label not in combined:
                combined.append(label)
        result[key] = combined[:MAX_ITEMS]
    return result
