"""自检脚本：不依赖 pytest，逐步打印 AC 证据需要的真实数值。

两种模式：

- 默认（订单验证环境）：读环境变量 `SITE_DATABASE_URL` 连 PostgreSQL 16，表结构必须已由
  `alembic upgrade head` 建出，脚本不建表、不回落 SQLite。
- `--offline-sqlite`（离线自检）：临时在内存 SQLite 上跑，**只用于没有数据库时自查**，
  输出首行会标明它不是订单验证环境。离线模式不覆盖迁移链。

用法：
    python scripts/selfcheck.py                    # PostgreSQL 16，订单验证环境
    python scripts/selfcheck.py --offline-sqlite   # 离线自检（非验证环境）
输出：每个检查项的期望值 / 实测值 / 判定，最后一行 SUMMARY。
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("site_home.service").setLevel(logging.ERROR)

from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings, resolve_database_url  # noqa: E402
from app.container import build_container  # noqa: E402
from app.db import build_engine  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models.base import Base  # noqa: E402
from app.seed import ORG_ID, SITE_ID, build_events, seed_all  # noqa: E402
from app.services.activity import MockActivityAdapter  # noqa: E402

MAX_BYTES = 50 * 1024
OFFLINE_DSN = "sqlite+pysqlite:///:memory:"


def make_client(events=None, *, raise_error=False, offline=False):
    if offline:
        engine = build_engine(OFFLINE_DSN)
        # 离线自检没有迁移链，只能按模型直接建表；这条路径不属于订单验证环境
        Base.metadata.create_all(engine)
        database_url = OFFLINE_DSN
    else:
        database_url = resolve_database_url()
        engine = build_engine(database_url)
    settings = Settings(
        database_url=database_url,
        default_org_id=ORG_ID,
        default_site_id=SITE_ID,
        max_response_bytes=MAX_BYTES,
        cache_max_age=60,
        cache_stale_while_revalidate=30,
        rate_limit=600,
        rate_limit_window_seconds=60,
        activity_mode="mock",
    )
    provider = MockActivityAdapter(events if events is not None else build_events(), raise_error=raise_error)
    container = build_container(settings, activity_provider=provider, engine=engine)
    with container.session_factory() as session:
        seed_all(session)
    app = create_app(settings, container=container)
    return TestClient(app)


def line(name: str, expected, actual, ok: bool) -> str:
    return f"[{'PASS' if ok else 'FAIL'}] {name} | expected={expected} | actual={actual}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scripts/selfcheck.py")
    parser.add_argument("--offline-sqlite", action="store_true",
                        help="离线自检：内存 SQLite，不是订单验证环境")
    args = parser.parse_args(argv)
    offline = bool(args.offline_sqlite)

    rows: list[str] = []
    if offline:
        print("MODE=offline-sqlite（离线自检，SQLite 内存库，不是订单验证环境，不覆盖 Alembic 迁移链）")
    else:
        print("MODE=postgresql16（订单验证环境，表结构由 alembic upgrade head 建出）")

    with make_client(raise_error=True, offline=offline) as client:
        response = client.get("/api/site/home")
        body = response.json()
        rows.append(line("AC1 status", 200, response.status_code, response.status_code == 200))
        rows.append(line("AC1 degraded", ["featured_events"], body["data"]["degraded"],
                         body["data"]["degraded"] == ["featured_events"]
                         and body["meta"]["degraded"] == body["data"]["degraded"]))
        failed = [s for s in body["data"]["sections"] if s["key"] == "featured_events"]
        rows.append(line("AC1 value is null", None, failed[0]["value"] if failed else "missing",
                         bool(failed) and failed[0]["value"] is None))

    with make_client(offline=offline) as client:
        response = client.get("/api/site/home")
        body = response.json()
        raw = response.content
        text = raw.decode("utf-8")
        keys = [s["key"] for s in body["data"]["sections"]]
        rows.append(line("AC2 draft leaked", 0, text.count("DO-NOT-EXPOSE"), text.count("DO-NOT-EXPOSE") == 0))
        rows.append(line("AC2 draft_only_block present", False, "draft_only_block" in keys,
                         "draft_only_block" not in keys))
        rows.append(line("AC3 body bytes", f"< {MAX_BYTES}", len(raw), len(raw) < MAX_BYTES))
        rows.append(line("AC3 base64", 0, text.count("base64"), "base64" not in text))
        rows.append(line("AC3 html", 0, text.count("<div"), "<div" not in text))
        rows.append(line("AC3 section order", "ascending", keys, keys == sorted(keys, key=lambda k: keys.index(k))))
        rows.append(line("AC1 clean degraded", [], body["data"]["degraded"], body["data"]["degraded"] == []))
        event_section = [s for s in body["data"]["sections"] if s["key"] == "featured_events"][0]
        rows.append(line("events count", 3, len(event_section["value"]), len(event_section["value"]) == 3))
        rows.append(line("event keys", ["cover_url", "event_type", "id", "start_at", "title"],
                         sorted(event_section["value"][0]),
                         sorted(event_section["value"][0]) == ["cover_url", "event_type", "id", "start_at", "title"]))
        etag = response.headers.get("etag")
        rows.append(line("cache etag", 'W/"..."', etag, bool(etag and etag.startswith('W/"'))))
        rows.append(line("cache control", "present", response.headers.get("cache-control"),
                         "max-age" in (response.headers.get("cache-control") or "")))
        rows.append(line("last modified", "present", response.headers.get("last-modified"),
                         response.headers.get("last-modified") is not None))
        again = client.get("/api/site/home", headers={"If-None-Match": etag})
        rows.append(line("conditional get", 304, again.status_code, again.status_code == 304))

    client = make_client(offline=offline)
    try:
        client.get("/api/site/home")
        ok = True
    except Exception as exc:  # noqa: BLE001
        ok = False
        rows.append(f"[FAIL] lifespan {exc}")
    finally:
        client.close()

    for row in rows:
        print(row)
    failures = sum(1 for row in rows if row.startswith("[FAIL]"))
    print(json.dumps({"SUMMARY": {"checks": len(rows), "failures": failures, "mode": "offline-sqlite" if offline else "postgresql16"}},
                     ensure_ascii=False))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
