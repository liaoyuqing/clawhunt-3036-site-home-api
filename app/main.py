"""应用装配：路由 + 缓存头中间件 + 限流中间件。"""

from __future__ import annotations

import logging

from fastapi import FastAPI

from app.api.site_home import router as site_router
from app.config import Settings, get_settings
from app.container import Container, build_container
from app.middleware.cache_headers import CacheHeaderMiddleware
from app.middleware.rate_limit import FixedWindowRateLimiter, RateLimitMiddleware

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


def create_app(
    settings: Settings | None = None,
    *,
    container: Container | None = None,
) -> FastAPI:
    resolved = settings or get_settings()
    app = FastAPI(
        title="会员空间平台 · 官网首页聚合接口",
        version="1.0.0",
        description="按 sort_order 返回已发布首页区块，下游失败按区块降级。",
    )
    app.state.container = container or build_container(resolved)

    limiter = FixedWindowRateLimiter(
        limit=resolved.rate_limit,
        window_seconds=resolved.rate_limit_window_seconds,
    )
    app.add_middleware(
        CacheHeaderMiddleware,
        max_age=resolved.cache_max_age,
        stale_while_revalidate=resolved.cache_stale_while_revalidate,
    )
    app.add_middleware(RateLimitMiddleware, limiter=limiter)

    app.include_router(site_router)

    @app.get("/healthz", tags=["ops"], summary="健康检查")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
