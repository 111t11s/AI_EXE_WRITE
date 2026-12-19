"""Keep the browser's frontend modules in sync with server updates."""

from pathlib import PurePosixPath

from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException


class FrontendFiles(StaticFiles):
    async def get_response(self, path, scope):
        try:
            response = await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            # 前端使用 clean URL（/library、/project/1/health 等）；未知路径回退到 SPA 入口。
            # 但 API 文档路由和带扩展名的静态资源仍按 404 处理，避免掩盖资源缺失。
            normalized = str(scope.get("path") or path).lstrip("/")
            if (exc.status_code != 404
                    or normalized.startswith(("api/", "docs", "redoc", "openapi.json"))
                    or PurePosixPath(normalized).suffix):
                raise
            response = await super().get_response("index.html", scope)
        # Revalidate HTML and its module dependencies, including cached 304s.
        response.headers["Cache-Control"] = "no-cache"
        return response
