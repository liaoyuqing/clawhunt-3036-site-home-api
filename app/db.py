"""数据库连接与 Session 工厂。"""

from __future__ import annotations

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings


def build_engine(database_url: str | None = None, *, echo: bool = False) -> Engine:
    """按 DSN 建 Engine；SQLite 用于本地与测试，PostgreSQL 16 用于部署。"""

    url = database_url or get_settings().database_url
    is_sqlite = url.startswith("sqlite")
    is_memory = is_sqlite and (":memory:" in url)
    connect_args = {"check_same_thread": False} if is_sqlite else {}
    kwargs: dict = {}
    if is_memory:
        # 内存库按连接隔离，必须复用同一条连接，否则每次 checkpoint 都看不到已建的表
        kwargs["poolclass"] = StaticPool
    return create_engine(
        url,
        echo=echo,
        future=True,
        pool_pre_ping=not is_sqlite,
        connect_args=connect_args,
        **kwargs,
    )


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)
