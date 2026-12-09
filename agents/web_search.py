"""通用网页检索：Bing 优先、360 兜底，只返回标题/摘要/链接，供模板整理使用。"""

import html
import re
from urllib.parse import quote_plus

import httpx

from core.app_logging import get_logger


logger = get_logger("web_search")
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/125.0 Safari/537.36")


class WebSearchError(RuntimeError):
    """联网检索失败，调用方应提示用户稍后重试。"""


def _clean(fragment: str) -> str:
    text = re.sub(r"<script.*?</script>", " ", fragment or "", flags=re.S | re.I)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _bing(query: str, limit: int, timeout: int) -> list[dict]:
    response = httpx.get(
        f"https://cn.bing.com/search?q={quote_plus(query)}&count={max(limit, 5)}&setlang=zh-CN",
        headers={"User-Agent": USER_AGENT, "Accept-Language": "zh-CN,zh;q=0.9"},
        timeout=timeout, follow_redirects=True)
    response.raise_for_status()
    blocks = re.split(r'<li[^>]+class="[^"]*b_algo[^"]*"', response.text)[1:]
    results = []
    for block in blocks:
        title = re.search(r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not title:
            continue
        snippet = re.search(r'<p[^>]*>(.*?)</p>', block, re.S) or \
            re.search(r'<div[^>]*class="[^"]*b_caption[^"]*"[^>]*>(.*?)</div>', block, re.S)
        results.append({
            "title": _clean(title.group(2)),
            "url": html.unescape(title.group(1)),
            "snippet": _clean(snippet.group(1)) if snippet else "",
        })
        if len(results) >= limit:
            break
    return results


def _so(query: str, limit: int, timeout: int) -> list[dict]:
    response = httpx.get(
        f"https://www.so.com/s?q={quote_plus(query)}",
        headers={"User-Agent": USER_AGENT, "Accept-Language": "zh-CN,zh;q=0.9"},
        timeout=timeout, follow_redirects=True)
    response.raise_for_status()
    blocks = re.split(r'<li[^>]+class="[^"]*res-list[^"]*"', response.text)[1:]
    results = []
    for block in blocks:
        title = re.search(r'<h3[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not title:
            continue
        snippet = re.search(r'<p[^>]*class="[^"]*res-desc[^"]*"[^>]*>(.*?)</p>', block, re.S)
        results.append({
            "title": _clean(title.group(2)),
            "url": html.unescape(title.group(1)),
            "snippet": _clean(snippet.group(1)) if snippet else "",
        })
        if len(results) >= limit:
            break
    return results


def search_web(query: str, limit: int = 8, timeout: int = 15) -> list[dict]:
    """检索并返回 [{title,url,snippet}]；两个来源都失败时抛出 WebSearchError。"""
    query = (query or "").strip()
    if len(query) < 2:
        raise WebSearchError("检索关键词太短")
    errors = []
    for name, search in (("bing", _bing), ("so", _so)):
        try:
            results = search(query, limit, timeout)
        except Exception as exc:
            errors.append(f"{name}:{type(exc).__name__}")
            continue
        if results:
            return results
        errors.append(f"{name}:empty")
    logger.warning("联网检索失败：来源=%s，关键词长度=%s", ",".join(errors), len(query))
    raise WebSearchError("联网检索失败，请检查服务器外网访问或稍后重试")
