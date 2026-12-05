"""页面、区块、区块条目三张表。

同一 page_type 的一个 slug 可以有多个版本：draft 版本只在后台存在，published 版本才对外返回。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import AuditMixin, Base, new_id


class SitePage(AuditMixin, Base):
    __tablename__ = "site_page"
    __table_args__ = (
        UniqueConstraint("org_id", "site_id", "page_type", "slug", "version", name="uq_site_page_scope_version"),
        # 状态机：draft -> published -> archived；只有 published 对外可见
        CheckConstraint("status in ('draft', 'published', 'archived')", name="site_page_status_allowed"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    page_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft", index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    sections: Mapped[list["PageSection"]] = relationship(
        back_populates="page",
        order_by="PageSection.sort_order",
        cascade="all, delete-orphan",
        lazy="raise",
    )


class PageSection(AuditMixin, Base):
    __tablename__ = "page_section"
    __table_args__ = (UniqueConstraint("page_id", "section_key", name="uq_page_section_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    page_id: Mapped[str] = mapped_column(ForeignKey("site_page.id", ondelete="CASCADE"), nullable=False, index=True)
    section_key: Mapped[str] = mapped_column(String(48), nullable=False)
    section_type: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    mode: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    trim_priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    page: Mapped[SitePage] = relationship(back_populates="sections", lazy="raise")
    items: Mapped[list["PageSectionItem"]] = relationship(
        back_populates="section",
        order_by="PageSectionItem.sort_order",
        cascade="all, delete-orphan",
        lazy="raise",
    )


class PageSectionItem(AuditMixin, Base):
    __tablename__ = "page_section_item"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    section_id: Mapped[str] = mapped_column(
        ForeignKey("page_section.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 卡片内容：PostgreSQL 16 上落成 jsonb，离线自检用的 SQLite 走通用 JSON
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=False, default=dict
    )

    section: Mapped[PageSection] = relationship(back_populates="items", lazy="raise")
