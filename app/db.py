"""数据库连接与 Session 工厂。

数据库角色分工（订单统一技术约定是 PostgreSQL 16 + Alembic）：

- **验证与部署**：PostgreSQL 16。表结构由 `alembic upgrade head` 建出（见
  `alembic/versions/0001_site_home.py`），应用不自行建表。连接串只从环境变量
  `SITE_DATABASE_URL` 读取，缺变量或非 PostgreSQL 直接报错，不回落 SQLite。
- **离线自检**：`scripts/selfcheck.py --offline-sqlite` 在临时目录建 SQLite **文件**库，
  表结构同样由 `alembic upgrade head` 建出（同一份迁移链，payload 在该方言上落成通用 JSON），
  仅用于没有数据库时的快速自查，**不是订单验证环境**。本模块不提供建表能力。
"""

from __future__ import annotations

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings


def build_engine(database_url: str | None = None, *, echo: bool = False) -> Engine:
    """按 DSN 建 Engine。

    不传 `database_url` 时走 `get_settings()`，即只有 PostgreSQL 16 连接串能通过；
    SQLite 分支仅供 `scripts/selfcheck.py` 的离线自检显式传入。
    """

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
