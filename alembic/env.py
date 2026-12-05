"""Alembic 运行环境：DSN 只从环境变量 SITE_DATABASE_URL 读取（PostgreSQL 16）。

不设默认值：缺变量或 scheme 不是 postgresql/postgres 时直接抛错，
避免迁移被悄悄跑到别的数据库上。

连接串直接交给 `create_engine`，不经过 alembic 的 ini 插值 —— 口令里含 `%`
（URL 百分号编码）时 `set_main_option` 会抛出 `invalid interpolation syntax`。
"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from app.config import resolve_database_url
from app.models.base import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata
DATABASE_URL = resolve_database_url()


def run_migrations_offline() -> None:
    context.configure(
        url=DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(DATABASE_URL, poolclass=pool.NullPool, future=True)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
