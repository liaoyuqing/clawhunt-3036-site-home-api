"""运行期配置：全部来自环境变量，仓库内不保存任何口令。"""

from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_MAX_RESPONSE_BYTES = 50 * 1024
DEFAULT_CACHE_MAX_AGE = 60
DEFAULT_CACHE_SWR = 30
DEFAULT_RATE_LIMIT = 600
DEFAULT_RATE_WINDOW_SECONDS = 60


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
        database_url=os.environ.get("SITE_DATABASE_URL", "sqlite+pysqlite:///./site_home.db"),
        default_org_id=os.environ.get("SITE_DEFAULT_ORG_ID", ""),
        default_site_id=os.environ.get("SITE_DEFAULT_SITE_ID", "site-demo-hub"),
        max_response_bytes=_int_env("SITE_MAX_RESPONSE_BYTES", DEFAULT_MAX_RESPONSE_BYTES),
        cache_max_age=_int_env("SITE_CACHE_MAX_AGE", DEFAULT_CACHE_MAX_AGE),
        cache_stale_while_revalidate=_int_env("SITE_CACHE_SWR", DEFAULT_CACHE_SWR),
        rate_limit=_int_env("SITE_RATE_LIMIT", DEFAULT_RATE_LIMIT),
        rate_limit_window_seconds=_int_env("SITE_RATE_WINDOW_SECONDS", DEFAULT_RATE_WINDOW_SECONDS),
        activity_mode=os.environ.get("SITE_ACTIVITY_MODE", "mock"),
    )
