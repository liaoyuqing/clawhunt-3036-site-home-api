"""建表与种子数据命令行入口。

用法：
    python -m app.cli init-db        # 按模型建表（SQLite 或 PostgreSQL 16 均可）
    python -m app.cli seed           # 写入虚构种子数据
    python -m app.cli report         # 直接跑一遍聚合，打印区块数、降级项与序列化字节数

部署环境用 Alembic 管理迁移，见 alembic/versions/0001_site_home.py。
"""

from __future__ import annotations

import argparse
import json

from app.config import get_settings
from app.container import build_container
from app.db import build_engine, build_session_factory
from app.models.base import Base
from app.seed import seed_all
from app.services import home_service


def cmd_init_db(_: argparse.Namespace) -> int:
    settings = get_settings()
    engine = build_engine(settings.database_url)
    Base.metadata.create_all(engine)
    print(json.dumps({"created": sorted(Base.metadata.tables)}, ensure_ascii=False))
    return 0


def cmd_seed(_: argparse.Namespace) -> int:
    settings = get_settings()
    engine = build_engine(settings.database_url)
    Base.metadata.create_all(engine)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        seed_all(session)
    print(json.dumps({"seeded": True}, ensure_ascii=False))
    return 0


def cmd_report(_: argparse.Namespace) -> int:
    settings = get_settings()
    engine = build_engine(settings.database_url)
    Base.metadata.create_all(engine)
    session_factory = build_session_factory(engine)
    from app.services.activity import MockActivityAdapter
    from app.seed import build_events

    with session_factory() as session:
        seed_all(session)
        payload = home_service.assemble(
            session,
            org_id=settings.default_org_id or "org-demo-hub",
            site_id=settings.default_site_id,
            activity_provider=MockActivityAdapter(build_events()),
        )
    payload = home_service.fit_to_budget(payload, settings.max_response_bytes)
    body = payload.to_json_bytes()
    summary = {
        "sections": len(payload.sections),
        "degraded": payload.degraded,
        "trimmed": payload.trimmed,
        "bytes": len(body),
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init-db").set_defaults(func=cmd_init_db)
    sub.add_parser("seed").set_defaults(func=cmd_seed)
    sub.add_parser("report").set_defaults(func=cmd_report)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
