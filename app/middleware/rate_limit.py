"""固定窗口限流中间件。

与 S4-SITE-002 的对接点：同样的 429 语义与 Retry-After，窗口按客户端标识（优先 X-Forwarded-For
第一段，缺省用连接地址）计数，阈值为 SITE_RATE_LIMIT 次 / SITE_RATE_LIMIT_WINDOW_SECONDS 秒。

进程内实现用于验证环境与本地；部署时把 FixedWindowRateLimiter 换成 Redis 版本即可，
中间件的构造参数与 429 响应结构不变，这是与 S4-SITE-002 共享的约定。
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

EXEMPT_PATH_PREFIXES = ("/healthz", "/openapi.json", "/docs", "/redoc")


@dataclass
class FixedWindowRateLimiter:
    limit: int = 600
    window_seconds: int = 60
    _hits: dict[str, tuple[float, int]] = field(default_factory=dict)

    def check(self, key: str, now: float | None = None) -> tuple[bool, int, int]:
        """返回 (是否放行, 剩余配额, 窗口剩余秒数)。"""

        moment = time.monotonic() if now is None else now
        window_start, count = self._hits.get(key, (moment, 0))
        if moment - window_start >= self.window_seconds:
            window_start, count = moment, 0
        count += 1
        self._hits[key] = (window_start, count)
        remaining = max(self.limit - count, 0)
        reset_in = max(int(self.window_seconds - (moment - window_start)), 1)
        return count <= self.limit, remaining, reset_in

    def reset(self) -> None:
        self._hits.clear()


def client_key(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "anonymous"


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, *, limiter: FixedWindowRateLimiter | None = None) -> None:
        super().__init__(app)
        self.limiter = limiter or FixedWindowRateLimiter()

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.url.path.startswith(EXEMPT_PATH_PREFIXES):
            return await call_next(request)

        allowed, remaining, reset_in = self.limiter.check(client_key(request))
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={
                    "error": {
                        "code": "rate_limited",
                        "message": "too many requests, retry later",
                        "retry_after_seconds": reset_in,
                    }
                },
                headers={"Retry-After": str(reset_in), "X-RateLimit-Remaining": "0"},
            )

        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(self.limiter.limit)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        return response
