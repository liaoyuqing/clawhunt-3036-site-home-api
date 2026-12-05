"""验证环境自检：表结构必须由 Alembic 迁移链建出，且始终跑在 PostgreSQL 16 上。

这组用例存在的理由是买方退返意见：订单【统一技术约定】点名 PostgreSQL 16 + Alembic，
表结构必须由迁移链建出才能合并。所以这里显式断言迁移版本、方言、
订单要求的统一列与唯一键，而不是靠 create_all 蒙混过去。
"""

from __future__ import annotations

import pytest
from sqlalchemy import inspect, text

from app.config import DatabaseUrlError, is_postgres_url, resolve_database_url

EXPECTED_TABLES = ("alembic_version", "industry_stat_metric", "page_section", "page_section_item", "site_page")
AUDIT_COLUMNS = ("id", "org_id", "site_id", "created_at", "created_by", "updated_at", "deleted_at")


def test_database_url_is_postgres(database_url):
    assert is_postgres_url(database_url)
    assert database_url.split(":", 1)[0].split("+", 1)[0] in ("postgresql", "postgres")


def test_missing_env_is_rejected(monkeypatch):
    monkeypatch.delenv("SITE_DATABASE_URL", raising=False)
    with pytest.raises(DatabaseUrlError):
        resolve_database_url()


@pytest.mark.parametrize("dsn", ["sqlite+pysqlite:///:memory:", "mysql+pymysql://u:p@db:3306/site"])
def test_non_postgres_url_is_rejected(monkeypatch, dsn):
    monkeypatch.setenv("SITE_DATABASE_URL", dsn)
    with pytest.raises(DatabaseUrlError):
        resolve_database_url()


def test_tables_created_by_migration(migrated_engine):
    tables = tuple(sorted(inspect(migrated_engine).get_table_names()))

    assert tables == EXPECTED_TABLES


def test_alembic_version_is_head(migrated_engine):
    with migrated_engine.connect() as connection:
        revision = connection.execute(text("select version_num from alembic_version")).scalar()

    assert revision == "0001_site_home"


def test_server_is_postgresql_16(migrated_engine):
    with migrated_engine.connect() as connection:
        version = connection.execute(text("select version()")).scalar()

    assert version.startswith("PostgreSQL 16")


def test_unified_audit_columns_present(migrated_engine):
    inspector = inspect(migrated_engine)
    for table in ("site_page", "page_section", "page_section_item", "industry_stat_metric"):
        columns = {column["name"] for column in inspector.get_columns(table)}
        assert set(AUDIT_COLUMNS) <= columns, table


def test_payload_column_is_jsonb(migrated_engine):
    """卡片内容在 PostgreSQL 16 上落成 jsonb（通用 JSON 只在离线自检的 SQLite 用）。"""

    with migrated_engine.connect() as connection:
        udt = connection.execute(
            text(
                "select udt_name from information_schema.columns"
                " where table_name = 'page_section_item' and column_name = 'payload'"
            )
        ).scalar()

    assert udt == "jsonb"


def test_site_page_unique_scope_version(migrated_engine):
    inspector = inspect(migrated_engine)
    uniques = {constraint["name"] for constraint in inspector.get_unique_constraints("site_page")}

    assert "uq_site_page_scope_version" in uniques


def test_status_check_constraint_applies(migrated_engine):
    from datetime import datetime, timezone

    with pytest.raises(Exception) as excinfo:
        with migrated_engine.begin() as connection:
            connection.execute(
                text(
                    "insert into site_page (id, page_type, slug, title, status, version, org_id, site_id,"
                    " created_at, updated_at) values (:id, 'home', 'bad-status', 'bad', 'unknown', 1,"
                    " 'org-probe', 'site-probe', :now, :now)"
                ),
                {"id": "probe-bad-status", "now": datetime.now(timezone.utc)},
            )

    assert "site_page_status_allowed" in str(excinfo.value)
