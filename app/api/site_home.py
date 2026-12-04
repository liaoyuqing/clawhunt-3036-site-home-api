"""GET /api/site/home：一次返回已发布首页的全部区块。"""

from __future__ import annotations

import json

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response

from app.services import home_service

router = APIRouter(prefix="/api/site", tags=["site"])


@router.get(
    "/home",
    summary="读取已发布首页的聚合区块",
    response_description="按 sort_order 排列的区块，降级区块的 value 为 null",
    responses={
        200: {"description": "聚合成功或部分降级；降级区块 value 为 null 且区块 key 列入 meta.degraded"},
        429: {"description": "触发限流，响应头带 Retry-After"},
    },
)
def read_home(
    request: Request,
    site_id: str | None = Query(default=None, max_length=36, description="站点标识，缺省取服务端配置"),
    org_id: str | None = Query(default=None, max_length=36, description="组织标识，缺省与站点一致"),
) -> Response:
    container = request.app.state.container
    settings = container.settings
    resolved_site = site_id or settings.default_site_id
    resolved_org = org_id or settings.default_org_id or resolved_site

    with container.session_factory() as session:
        payload = home_service.assemble(
            session,
            org_id=resolved_org,
            site_id=resolved_site,
            activity_provider=container.activity_provider,
        )

    payload = home_service.fit_to_budget(payload, settings.max_response_bytes)
    body = payload.to_json_bytes()

    return Response(
        content=body,
        status_code=200,
        media_type="application/json",
    )
