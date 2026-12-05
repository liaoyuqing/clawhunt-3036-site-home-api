"""自检脚本：不依赖 pytest，逐步打印 AC 证据需要的真实数值。

两种模式，**表结构都只由 Alembic 迁移链建出**，脚本里没有任何 `create_all`：

- 默认（订单验证环境）：读环境变量 `SITE_DATABASE_URL` 连 PostgreSQL 16，表结构必须已由
  `alembic upgrade head` 建出，脚本不建表、不回落 SQLite。
- `--offline-sqlite`（离线自检）：在临时目录建一个 SQLite **文件**库，先用同一条迁移链
  `command.upgrade(cfg, "head")` 建表（迁移里的 `JSON().with_variant(JSONB, "postgresql")`
  在该方言上落成通用 JSON），再复用该库跑同一套检查，结束后删掉临时文件。
  输出首行标明它不是订单验证环境。

用法：
    python scripts/selfcheck.py                    # PostgreSQL 16，订单验证环境
    python scripts/selfcheck.py --offline-sqlite   # 离线自检（非验证环境，同样走迁移链）
输出：每个检查项的期望值 / 实测值 / 判定，最后一行 SUMMARY。
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("site_home.service").setLevel(logging.ERROR)

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings, resolve_database_url  # noqa: E402
from app.container import build_container  # noqa: E402
from app.db import build_engine  # noqa: E402
from app.main import create_app  # noqa: E402
from app.seed import ORG_ID, SITE_ID, build_events, seed_all  # noqa: E402
from app.services.activity import MockActivityAdapter  # noqa: E402

MAX_BYTES = 50 * 1024
PROJECT_ROOT = Path(__file__).resolve().parents[1]
_OFFLINE_DIR: Path | None = None
_OFFLINE_DSN: str | None = None


def prepare_offline_database() -> str:
    """离线自检库：临时目录里的 SQLite 文件，表结构由同一条 Alembic 迁移链建出。"""

    global _OFFLINE_DIR, _OFFLINE_DSN
    if _OFFLINE_DSN:
        return _OFFLINE_DSN
    _OFFLINE_DIR = Path(tempfile.mkdtemp(prefix="site-home-offline-"))
    dsn = "sqlite+pysqlite:///" + (_OFFLINE_DIR / "selfcheck.db").as_posix()
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    # 显式写入 sqlalchemy.url：SQLite 路径不含口令与 %，不会被 ini 插值咬到
    config.set_main_option("sqlalchemy.url", dsn)
    command.upgrade(config, "head")
    _OFFLINE_DSN = dsn
    return dsn


def cleanup_offline_database() -> None:
    global _OFFLINE_DIR, _OFFLINE_DSN
    if _OFFLINE_DIR is not None:
        shutil.rmtree(_OFFLINE_DIR, ignore_errors=True)
        _OFFLINE_DIR = None
        _OFFLINE_DSN = None


def make_client(events=None, *, raise_error=False, offline=False):
    if offline:
        # 迁移已把表建好，这里只连库，不建表
        database_url = prepare_offline_database()
        engine = build_engine(database_url)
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
                        help="离线自检：临时 SQLite 文件库，表同样由 Alembic 迁移链建出，不是订单验证环境")
    args = parser.parse_args(argv)
    offline = bool(args.offline_sqlite)

    rows: list[str] = []
    if offline:
        print("MODE=offline-sqlite（离线自检：SQLite 文件库，表结构同样由 Alembic 迁移链建出，不是订单验证环境）")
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

    cleanup_offline_database()

    for row in rows:
        print(row)
    failures = sum(1 for row in rows if row.startswith("[FAIL]"))
    print(json.dumps({"SUMMARY": {"checks": len(rows), "failures": failures, "mode": "offline-sqlite" if offline else "postgresql16"}},
                     ensure_ascii=False))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
