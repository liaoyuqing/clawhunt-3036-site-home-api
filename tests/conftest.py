"""测试夹具：内存库、种子数据、可注入故障的活动适配器。"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.container import build_container
from app.db import build_engine
from app.main import create_app
from app.models.base import Base
from app.seed import ORG_ID, SITE_ID, build_draft_page, build_events, build_published_page, build_stats
from app.services.activity import ActivityUnavailable, EventCard, MockActivityAdapter

MAX_BYTES = 50 * 1024


class FlakyActivityProvider:
    """可控活动数据源：默认走真实 mock，raise_error=True 时模拟下游不可用。"""

    def __init__(self, events: list[EventCard] | None = None, *, raise_error: bool = False) -> None:
        self.events = events if events is not None else build_events()
        self.raise_error = raise_error
        self.calls = 0

    def list_public_upcoming(self, limit: int = 3):
        self.calls += 1
        if self.raise_error:
            raise ActivityUnavailable("activity module unavailable")
        # 复用生产适配器：可见性与时间窗判断只保留一份实现
        adapter = MockActivityAdapter(self.events)
        return adapter.list_public_upcoming(limit)


def make_settings(**overrides) -> Settings:
    base = dict(
        database_url="sqlite+pysqlite:///:memory:",
        default_org_id=ORG_ID,
        default_site_id=SITE_ID,
        max_response_bytes=MAX_BYTES,
        cache_max_age=60,
        cache_stale_while_revalidate=30,
        rate_limit=600,
        rate_limit_window_seconds=60,
        activity_mode="mock",
    )
    base.update(overrides)
    return Settings(**base)


@pytest.fixture()
def provider() -> FlakyActivityProvider:
    return FlakyActivityProvider()


@pytest.fixture()
def client(provider: FlakyActivityProvider) -> Iterator[TestClient]:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    settings = make_settings()
    container = build_container(settings, activity_provider=provider, engine=engine)
    with container.session_factory() as session:
        build_published_page(session)
        build_stats(session)
        session.commit()
    app = create_app(settings, container=container)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def client_with_draft(client: TestClient, provider: FlakyActivityProvider) -> TestClient:
    """同一 slug 同时存在 published 与 draft 两版。"""

    container = client.app.state.container
    with container.session_factory() as session:
        from sqlalchemy import select

        from app.models.site import SitePage

        published = session.execute(select(SitePage).where(SitePage.status == "published")).scalars().first()
        build_draft_page(session, published)
        session.commit()
    return client


@pytest.fixture()
def broken_client(provider: FlakyActivityProvider, client: TestClient) -> TestClient:
    provider.raise_error = True
    return client
