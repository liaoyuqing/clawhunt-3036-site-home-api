"""首页聚合读取所需的三张页面表与产业统计快照表

Revision ID: 0001_site_home
Revises:
Create Date: 2026-12-04

说明：
- 业务表统一列 org_id / site_id / created_at / created_by / updated_at / deleted_at（软删除）；
- site_page 用 (org_id, site_id, page_type, slug, version) 唯一，status 只允许 draft/published/archived；
- page_section.payload 存卡片内容：PostgreSQL 16 上落成 jsonb（`sa.JSON().with_variant(JSONB, "postgresql")`），
  其他方言（例如离线自检用的 SQLite）落成通用 JSON —— 同一份迁移链能跑完，不用另开 `create_all` 分支。
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision = "0001_site_home"
down_revision = None
branch_labels = None
depends_on = None

AUDIT_COLUMNS = (
    sa.Column("org_id", sa.String(36), nullable=False),
    sa.Column("site_id", sa.String(36), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("created_by", sa.String(64), nullable=False, server_default="system"),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
)


def upgrade() -> None:
    op.create_table(
        "site_page",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("page_type", sa.String(32), nullable=False),
        sa.Column("slug", sa.String(64), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        *AUDIT_COLUMNS,
        sa.CheckConstraint("status in ('draft', 'published', 'archived')", name="site_page_status_allowed"),
        sa.UniqueConstraint("org_id", "site_id", "page_type", "slug", "version", name="uq_site_page_scope_version"),
    )
    op.create_index("ix_site_page_scope_status", "site_page", ["org_id", "site_id", "page_type", "status"])

    op.create_table(
        "page_section",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("page_id", sa.String(36), sa.ForeignKey("site_page.id", ondelete="CASCADE"), nullable=False),
        sa.Column("section_key", sa.String(48), nullable=False),
        sa.Column("section_type", sa.String(32), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("mode", sa.String(16), nullable=False, server_default="manual"),
        sa.Column("trim_priority", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        *AUDIT_COLUMNS,
        sa.UniqueConstraint("page_id", "section_key", name="uq_page_section_key"),
    )
    op.create_index("ix_page_section_page_sort", "page_section", ["page_id", "sort_order"])

    op.create_table(
        "page_section_item",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "section_id", sa.String(36), sa.ForeignKey("page_section.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("payload", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=False),
        *AUDIT_COLUMNS,
    )
    op.create_index("ix_page_section_item_section_sort", "page_section_item", ["section_id", "sort_order"])

    op.create_table(
        "industry_stat_metric",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("stat_ref", sa.String(48), nullable=False),
        sa.Column("label", sa.String(64), nullable=False),
        sa.Column("metric_key", sa.String(48), nullable=False),
        sa.Column("period_label", sa.String(16), nullable=False),
        sa.Column("value_int", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("unit", sa.String(16), nullable=False, server_default="count"),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        *AUDIT_COLUMNS,
    )
    op.create_index("ix_industry_stat_metric_ref", "industry_stat_metric", ["stat_ref", "captured_at"])


def downgrade() -> None:
    op.drop_index("ix_industry_stat_metric_ref", table_name="industry_stat_metric")
    op.drop_table("industry_stat_metric")
    op.drop_index("ix_page_section_item_section_sort", table_name="page_section_item")
    op.drop_table("page_section_item")
    op.drop_index("ix_page_section_page_sort", table_name="page_section")
    op.drop_table("page_section")
    op.drop_index("ix_site_page_scope_status", table_name="site_page")
    op.drop_table("site_page")
