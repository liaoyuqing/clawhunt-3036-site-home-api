"""测试夹具：PostgreSQL 16（由 Alembic 迁移建表）+ 种子数据 + 可注入故障的活动适配器。

验证环境约定（订单【统一技术约定】）：
- 连接串只从环境变量 `SITE_DATABASE_URL` 读取，且必须是 PostgreSQL；
  缺变量或 scheme 不是 postgresql/postgres 时直接抛 `DatabaseUrlError`，**不回落 SQLite**。
- 表结构由 `alembic upgrade head` 建出，测试**不做** `Base.metadata.create_all`。
  会话级夹具会对目标库执行一次迁移到 head，并在 `test_migration_state` 里断言
  `alembic_version` 确实停在 `0001_site_home`。
- 每个用例开始前清空业务表，保证用例之间互不影响。
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.config import Settings, resolve_database_url
from app.container import build_container
from app.db import build_engine
from app.main import create_app
from app.seed import ORG_ID, SITE_ID, build_draft_page, build_events, build_published_page, build_stats
from app.services.activity import ActivityUnavailable, EventCard, MockActivityAdapter

MAX_BYTES = 50 * 1024
PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_REVISION = "0001_site_home"
BUSINESS_TABLES = ("page_section_item", "page_section", "site_page", "industry_stat_metric")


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
        # 只有 PostgreSQL 16 连接串能走到这里：取值本身由 resolve_database_url 把关
        database_url=resolve_database_url(),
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


def _alembic_config() -> Config:
    """迁移脚本位置来自 alembic.ini，连接串由 alembic/env.py 从环境变量解析。"""

    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    return config


@pytest.fixture(scope="session")
def database_url() -> str:
    """缺变量或非 PostgreSQL 时在这里就失败，用例不会退化成 SQLite。"""

    return resolve_database_url()


@pytest.fixture(scope="session")
def migrated_engine(database_url: str) -> Iterator[Engine]:
    """对目标库执行 `alembic upgrade head`，表结构只能由迁移链建出。"""

    command.upgrade(_alembic_config(), "head")
    engine = build_engine(database_url)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def engine(migrated_engine: Engine) -> Engine:
    """清空业务表，保持用例隔离（迁移版本表保留）。"""

    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE " + ", ".join(BUSINESS_TABLES)))
    return migrated_engine


@pytest.fixture()
def provider() -> FlakyActivityProvider:
    return FlakyActivityProvider()


@pytest.fixture()
def client(engine: Engine, provider: FlakyActivityProvider) -> Iterator[TestClient]:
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


@pytest.fixture()
def tiny_limit_client(engine: Engine, provider: FlakyActivityProvider) -> Iterator[TestClient]:
    """限流用例专用：窗口配额压到 3 次 / 60 秒。

    真实配额是 600 次 / 60 秒，逐次打到 PostgreSQL 上跑满 600 次会跨过窗口边界，
    用例就会假失败；这里只验证「超限返回 429 + Retry-After」的语义，与配额数值无关。
    """

    settings = make_settings(rate_limit=3)
    container = build_container(settings, activity_provider=provider, engine=engine)
    with container.session_factory() as session:
        build_published_page(session)
        build_stats(session)
        session.commit()
    app = create_app(settings, container=container)
    with TestClient(app) as test_client:
        yield test_client
