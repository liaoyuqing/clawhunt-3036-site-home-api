"""运行期配置：全部来自环境变量，仓库内不保存任何口令。

数据库约定（订单统一技术约定）：验证环境是 PostgreSQL 16，连接串只从环境变量
`SITE_DATABASE_URL` 读取。缺变量、或 scheme 不是 postgresql/postgres 时**直接报错**，
不会静默回落到 SQLite —— 回落到 SQLite 会让「迁移链建表 + PostgreSQL 16 实跑」这件事
悄悄失效。SQLite 只用于 `scripts/selfcheck.py` 的离线自检：那一处在临时目录建 SQLite
文件库，**表结构同样由 alembic 迁移链建出**（不是 `create_all`），并在输出首行标明它
不是订单验证环境。
"""

from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_MAX_RESPONSE_BYTES = 50 * 1024
DEFAULT_CACHE_MAX_AGE = 60
DEFAULT_CACHE_SWR = 30
DEFAULT_RATE_LIMIT = 600
DEFAULT_RATE_WINDOW_SECONDS = 60

DATABASE_URL_ENV = "SITE_DATABASE_URL"
POSTGRES_SCHEMES = ("postgresql", "postgres")


class DatabaseUrlError(RuntimeError):
    """连接串缺失或不是 PostgreSQL：按订单约定直接失败，不回落 SQLite。"""


def is_postgres_url(url: str) -> bool:
    """判断 DSN 的 driver scheme 是否为 PostgreSQL（含 `postgresql+psycopg` 这类写法）。"""

    scheme = (url or "").split(":", 1)[0].split("+", 1)[0].strip().lower()
    return scheme in POSTGRES_SCHEMES


def resolve_database_url(env_name: str = DATABASE_URL_ENV) -> str:
    """只从环境变量取 PostgreSQL 连接串；取不到就报错，绝不回退到别种数据库。"""

    raw = os.environ.get(env_name, "").strip()
    if not raw:
        raise DatabaseUrlError(
            f"{env_name} 未设置：本单验证环境固定为 PostgreSQL 16，"
            "请先导出该变量再运行；不提供 SQLite 回落。"
        )
    if not is_postgres_url(raw):
        scheme = (raw.split(":", 1)[0] or "").strip()
        raise DatabaseUrlError(
            f"{env_name} 的 scheme 是 {scheme or '(空)'}，不是 PostgreSQL："
            "本单验证环境固定为 PostgreSQL 16（scheme 需为 postgresql 或 postgres），"
            "不提供 SQLite 回落。"
        )
    return raw


@dataclass(frozen=True)
class Settings:
    """单个进程的只读配置快照。"""

    database_url: str
    default_org_id: str
    default_site_id: str
    max_response_bytes: int
    cache_max_age: int
    cache_stale_while_revalidate: int
    rate_limit: int
    rate_limit_window_seconds: int
    activity_mode: str


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    return int(raw)


def get_settings() -> Settings:
    return Settings(
        database_url=resolve_database_url(),
        default_org_id=os.environ.get("SITE_DEFAULT_ORG_ID", ""),
        default_site_id=os.environ.get("SITE_DEFAULT_SITE_ID", "site-demo-hub"),
        max_response_bytes=_int_env("SITE_MAX_RESPONSE_BYTES", DEFAULT_MAX_RESPONSE_BYTES),
        cache_max_age=_int_env("SITE_CACHE_MAX_AGE", DEFAULT_CACHE_MAX_AGE),
        cache_stale_while_revalidate=_int_env("SITE_CACHE_SWR", DEFAULT_CACHE_SWR),
        rate_limit=_int_env("SITE_RATE_LIMIT", DEFAULT_RATE_LIMIT),
        rate_limit_window_seconds=_int_env("SITE_RATE_LIMIT_WINDOW_SECONDS", DEFAULT_RATE_WINDOW_SECONDS),
        activity_mode=os.environ.get("SITE_ACTIVITY_MODE", "mock"),
    )
