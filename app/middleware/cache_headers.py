"""缓存头中间件：ETag / Last-Modified / Cache-Control，并对 If-None-Match 回 304。

与 S4-SITE-002 的对接点（同样三个头、同样的语义）：
- ETag 由响应体 sha256 前 16 位十六进制生成，形如 W/"<hex>"，弱校验；
- Last-Modified 取响应体 meta.generated_at，截到秒，用 HTTP 日期格式；
- Cache-Control: public, max-age=<max_age>, stale-while-revalidate=<swr>。
上游边缘缓存按这三个头做协商，不需要额外配置。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from email.utils import format_datetime

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

ETAG_HEADER = "etag"
LAST_MODIFIED_HEADER = "last-modified"
CACHE_CONTROL_HEADER = "cache-control"
CACHEABLE_PATH_PREFIX = "/api/site"
CACHEABLE_METHODS = frozenset({"GET", "HEAD"})


def build_etag(body: bytes) -> str:
    digest = hashlib.sha256(body).hexdigest()[:16]
    return f'W/"{digest}"'


def _generated_at(body: bytes) -> datetime | None:
    """从 meta.generated_at 取时间，并截断到秒（HTTP 日期只到秒）。"""

    try:
        document = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    raw = (document.get("meta") or {}).get("generated_at")
    if not isinstance(raw, str):
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).replace(microsecond=0)


class CacheHeaderMiddleware(BaseHTTPMiddleware):
    """只对 /api/site 下的 GET/HEAD 成功响应加缓存头，其余请求原样透传。"""

    def __init__(self, app, *, max_age: int = 60, stale_while_revalidate: int = 30) -> None:
        super().__init__(app)
        self.max_age = max_age
        self.stale_while_revalidate = stale_while_revalidate

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        if not self._is_cacheable(request, response):
            return response

        body = b"".join([chunk async for chunk in response.body_iterator])  # type: ignore[attr-defined]
        headers = dict(response.headers)
        headers.pop(CACHE_CONTROL_HEADER, None)

        etag = build_etag(body)
        headers[ETAG_HEADER] = etag
        stamped = _generated_at(body)
        if stamped is not None:
            headers[LAST_MODIFIED_HEADER] = format_datetime(stamped, usegmt=True)
        headers[CACHE_CONTROL_HEADER] = (
            f"public, max-age={self.max_age}, stale-while-revalidate={self.stale_while_revalidate}"
        )

        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers=headers, media_type=None)

        return Response(
            content=body,
            status_code=response.status_code,
            headers=headers,
            media_type=response.media_type,
            background=response.background,
        )

    def _is_cacheable(self, request: Request, response: Response) -> bool:
        return (
            request.method in CACHEABLE_METHODS
            and response.status_code == 200
            and request.url.path.startswith(CACHEABLE_PATH_PREFIX)
        )
