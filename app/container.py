"""进程级依赖容器：把配置、Session 工厂、活动适配器绑在一起，便于测试替换。"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.db import build_engine, build_session_factory
from app.services.activity import ActivityProvider, MockActivityAdapter


@dataclass
class Container:
    settings: Settings
    engine: Engine
    session_factory: sessionmaker[Session]
    activity_provider: ActivityProvider


def build_container(
    settings: Settings | None = None,
    *,
    activity_provider: ActivityProvider | None = None,
    engine: Engine | None = None,
) -> Container:
    resolved = settings or get_settings()
    resolved_engine = engine or build_engine(resolved.database_url)
    return Container(
        settings=resolved,
        engine=resolved_engine,
        session_factory=build_session_factory(resolved_engine),
        activity_provider=activity_provider or MockActivityAdapter(),
    )
