"""数据命令行入口（表结构由 Alembic 迁移创建，这里不再自行建表）。

用法：
    alembic upgrade head             # 建表：唯一入口，订单验证环境为 PostgreSQL 16
    python -m app.cli check-schema   # 核对当前库里的表与迁移版本（应为 0001_site_home）
    python -m app.cli seed           # 写入虚构种子数据
    python -m app.cli report         # 直接跑一遍聚合，打印区块数、降级项与序列化字节数

连接串只从环境变量 `SITE_DATABASE_URL` 读取，且必须是 PostgreSQL；
缺变量或非 PostgreSQL 时直接报错，不会回落 SQLite。
"""

from __future__ import annotations

import argparse
import json

from sqlalchemy import inspect, text

from app.config import get_settings
from app.db import build_engine, build_session_factory
from app.seed import seed_all
from app.services import home_service

EXPECTED_TABLES = ("alembic_version", "industry_stat_metric", "page_section", "page_section_item", "site_page")


def cmd_check_schema(_: argparse.Namespace) -> int:
    """核对表结构与迁移版本；表不是迁移建出来的就返回非 0。"""

    settings = get_settings()
    engine = build_engine(settings.database_url)
    tables = sorted(inspect(engine).get_table_names())
    with engine.connect() as connection:
        version = connection.execute(text("select version_num from alembic_version")).scalar()
    ok = tuple(tables) == EXPECTED_TABLES and version == "0001_site_home"
    print(json.dumps(
        {"tables": tables, "alembic_version": version, "expected_version": "0001_site_home", "ok": ok},
        ensure_ascii=False,
    ))
    return 0 if ok else 1


def cmd_seed(_: argparse.Namespace) -> int:
    settings = get_settings()
    engine = build_engine(settings.database_url)
    session_factory = build_session_factory(engine)
    with session_factory() as session:
        seed_all(session)
    print(json.dumps({"seeded": True}, ensure_ascii=False))
    return 0


def cmd_report(_: argparse.Namespace) -> int:
    settings = get_settings()
    engine = build_engine(settings.database_url)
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
        "database": engine.dialect.name,
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check-schema").set_defaults(func=cmd_check_schema)
    sub.add_parser("seed").set_defaults(func=cmd_seed)
    sub.add_parser("report").set_defaults(func=cmd_report)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
